"""Deterministic high-risk ambiguity and missing-slot policy.

The model may phrase a clarification, but it cannot decide to bypass these
business-risk gates.
"""
from __future__ import annotations

from functools import lru_cache
import re

from .schema_catalog import SCHEMA_CATALOG
from .semantic_contract import conflict as contract_conflict
from .dense_embedding import similarities
from .intent_patterns import parse_customer_spend_ranking, parse_music_analysis, parse_customer_count


PREFERENCE = re.compile(r"最喜欢|偏好(?:哪|什么|的)?|最受欢迎|最好卖|最畅销|最热门|热门")
PREFERENCE_METRICS = {
    "purchase_quantity": ("购买数量", ("购买数量", "购买量", "销量", "按数量")),
    "revenue": ("消费金额", ("消费金额", "购买金额", "销售额", "按金额")),
    "customer_count": ("购买客户人数", ("客户人数", "购买人数", "客户数量", "去重客户", "按人数")),
}
GENERIC_MUSIC = re.compile(r"(?:哪种|哪类|什么|最喜欢的|偏好的)?音乐")
EXPLICIT_MUSIC_DIMENSIONS = {
    "Genre": ("音乐类型", ("音乐类型", "流派", "曲风", "音乐风格", "类型")),
    "Track": ("具体曲目", ("曲目", "歌曲", "单曲", "歌名", "歌曲标题", "曲目标题")),
    "Artist": ("艺术家", ("艺术家", "歌手", "乐队")),
    "Album": ("专辑", ("专辑", "唱片")),
}
GROWTH = re.compile(r"增长率|同比|环比")
PERIOD = re.compile(r"20\d{2}|本期|基期|去年|今年|上月|本月|上季度|本季度|同比|环比")
METRIC_WORD = re.compile(r"销售额|收入|销量|客户数|订单数|利润|毛利|成本|退款")
VAGUE_MONEY = re.compile(r"流水|金额(?:是多少|多少|排名|最高)?")
# Plain “是多少/多少” is also used for scalar measures such as profit or
# temperature, so it is not enough evidence for a count intent. Require an
# explicit count noun, classifier, or “有多少” construction.
COUNT_REQUEST = re.compile(r"数量|有多少|多少(?:个|位|名|张|首|条)")
RANKING = re.compile(r"排名|排行|前\s*[一二三四五六七八九十\d]+|最高|最多|最低|最少")
EXPLICIT_RANKING_METRIC = re.compile(r"销售额|收入|消费|金额|销量|购买量|购买数量|客户人数|客户数|订单数|退款|利润|毛利|成本|卖得|卖出|最畅销")
EXPLICIT_FINANCIAL_METRIC = re.compile(r"订单金额|净销售额|退款金额|消费金额|销售额|收入金额|成本金额|毛利")
DIMENSION_WORDS = ("客户", "国家", "区域", "音乐类型", "流派", "艺术家", "专辑", "曲目", "订单", "员工", "播放列表")
SOURCE_HINTS = {
    "local_demo": ("华东", "华南", "华北", "经营", "退款", "服务区域"),
    "Chinook": ("音乐", "曲目", "流派", "艺术家", "专辑", "客户", "国家", "订单", "发票"),
}

PREFERENCE_POSITIVE_PROTOTYPES = (
    "用户最偏爱哪种产品", "哪类商品最受欢迎", "客户心头好是什么",
    "哪种商品最吃香", "哪个类别最好卖",
)
PREFERENCE_NEGATIVE_PROTOTYPES = (
    "金额是多少", "谁的购买金额最高", "报告中有多少人", "数量是多少", "销售额排名",
)


@lru_cache(maxsize=256)
def _semantic_preference(question: str) -> bool:
    """Recognize unseen preference slang with a local contrastive classifier.

    Positive similarity alone is unsafe (for example “购买金额最高” also
    resembles “最好卖”).  Require both an absolute score and a margin over
    counter-examples so the program still owns the final risk decision.
    """
    if PREFERENCE.search(question):
        return True
    if not re.search(r"哪|什么|最|好|火|香|爱|选", question):
        return False
    prototypes = [*PREFERENCE_POSITIVE_PROTOTYPES, *PREFERENCE_NEGATIVE_PROTOTYPES]
    scores = similarities(question, prototypes)
    if not scores:
        return False
    positive = max(scores[:len(PREFERENCE_POSITIVE_PROTOTYPES)])
    negative = max(scores[len(PREFERENCE_POSITIVE_PROTOTYPES):])
    return positive >= 0.38 and positive - negative >= 0.08


def _preference_contract(question: str, contracts: list[dict]) -> dict | None:
    for contract in contracts:
        aliases = set(contract.get("aliases", []))
        if aliases.intersection({"最喜欢", "偏好", "偏好度"}) and any(alias in question for alias in aliases):
            return contract
    return None


def _metric_candidates(question: str) -> list[dict]:
    candidates = []
    for metric in SCHEMA_CATALOG.get("metrics", []):
        aliases = [alias for alias in metric.get("aliases", []) if alias in question]
        if not aliases:
            continue
        dimension_hits = [hint for hint in metric.get("dimension_hints", []) if hint in question]
        source_hits = [hint for hint in SOURCE_HINTS.get(metric.get("source", ""), ()) if hint in question]
        score = max(map(len, aliases)) * 10 + len(dimension_hits) * 5 + len(source_hits) * 2
        if metric.get("dimension_hints") and not dimension_hits:
            score -= 3
        candidates.append({
            "id": metric["name"], "label": metric.get("business_name", metric["name"]),
            "source": metric.get("source"), "expression": metric.get("expression"),
            "matched_aliases": aliases, "dimension_hits": dimension_hits,
            "source_hits": source_hits, "score": score,
        })
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates


def _entity_candidates(question: str) -> list[dict]:
    matches = []
    for table in SCHEMA_CATALOG.get("tables", []):
        names = [table.get("meaning", ""), *table.get("aliases", [])]
        hits = [name for name in names if name and name in question]
        if hits:
            matches.append({"table": table["name"], "label": table.get("meaning", table["name"]),
                            "source": table.get("source"), "matched_aliases": hits})
    return matches


def analyze(question: str, contracts: list[dict] | None = None) -> dict:
    """Create reusable semantic candidates before either rules or an LLM run."""
    contracts = contracts or []
    contract_hits = []
    for contract in contracts:
        aliases = [alias for alias in contract.get("aliases", []) if alias and alias in question]
        if aliases:
            contract_hits.append({"id": contract["id"], "canonical_name": contract["canonical_name"],
                                  "matched_aliases": aliases, "document": contract["document"],
                                  "formula": contract.get("formula")})
    metrics = _metric_candidates(question)
    entities = _entity_candidates(question)
    return {
        "contracts": contract_hits,
        "metric_candidates": metrics,
        "entity_candidates": entities,
        "operators": {
            "preference": _semantic_preference(question),
            "growth": bool(GROWTH.search(question)),
            "ranking": bool(RANKING.search(question)),
            "count": bool(COUNT_REQUEST.search(question)),
        },
    }


def required_clarification(question: str, contracts: list[dict] | None = None) -> dict | None:
    contracts = contracts or []
    analysis = analyze(question, contracts)
    conflicting = contract_conflict(question, contracts)
    if conflicting:
        return {
            "slot": "semantic_contract_source",
            "question": "检测到多份可信业务文档对同一指标给出不同口径，请选择本次采用的来源文档。",
            "options": [
                {
                    "value": f"{item['document']}:{item['sha256'][:12]}",
                    "label": f"采用 {item['document']}（第 {item['page']} 页）：{item['definition']}",
                }
                for item in conflicting
            ],
            "reason": "可信来源之间存在定义、公式、时间口径、单位或默认范围冲突，程序禁止静默选择。",
            "policy": "trusted_contract_conflict_requires_source_selection",
            "semantic_analysis": analysis,
        }
    # The shared slot parser already resolved an explicit entity, metric and
    # ranking direction. Do not let a separate keyword list re-introduce a
    # false ambiguity for phrases such as “哪个顾客花钱最少”.
    if parse_customer_spend_ranking(question):
        return None
    # A complete compositional parse is stronger evidence than isolated words.
    # Once source/filter/dimension/metric/operator are all bound, asking the
    # user to select the metric again only creates a clarification loop.
    if parse_music_analysis(question):
        return None
    if parse_customer_count(question):
        return None
    if (re.search(r"20\d{2}", question) and re.search(r"Chinook\s*音乐商店", question, re.I)
            and re.search(r"销售额|收入", question)):
        return None
    if analysis["operators"]["preference"]:
        chosen = [key for key, (_, words) in PREFERENCE_METRICS.items() if any(word in question for word in words)]
        if not chosen and _preference_contract(question, contracts) is None:
            return {
                "slot": "preference_metric",
                "question": "你说的“最喜欢”希望按哪种口径判断：购买数量、消费金额，还是购买客户人数？",
                "options": [
                    {"value": key, "label": label}
                    for key, (label, _) in PREFERENCE_METRICS.items()
                ],
                "reason": "该词存在多个可执行口径，且可能改变排名结果；业务文档未提供唯一约定。",
                "policy": "document_contract_then_result_sensitive_clarification",
                "semantic_analysis": analysis,
            }
        # A metric does not determine the grouping grain.  “音乐” can mean a
        # genre, track, artist or album and these can produce different winners.
        # Keep this as a second independent slot instead of silently mapping the
        # generic noun to Genre after the user has selected a metric.
        explicit_dimensions = [
            key for key, (_, aliases) in EXPLICIT_MUSIC_DIMENSIONS.items()
            if any(alias in question for alias in aliases)
        ]
        if GENERIC_MUSIC.search(question) and not explicit_dimensions:
            return {
                "slot": "preference_dimension",
                "question": "你希望按什么层级判断音乐偏好：音乐类型、具体曲目、艺术家，还是专辑？",
                "options": [
                    {"value": key, "label": f"按{label}"}
                    for key, (label, _) in EXPLICIT_MUSIC_DIMENSIONS.items()
                ],
                "reason": "“音乐”没有唯一统计粒度，不同分组层级可能产生不同结果。",
                "policy": "result_sensitive_dimension_requires_clarification",
                "semantic_analysis": analysis,
            }

    if GROWTH.search(question):
        missing = []
        if not METRIC_WORD.search(question):
            missing.append("指标")
        if len(PERIOD.findall(question)) < 2 and "同比" not in question and "环比" not in question:
            missing.extend(["基期", "本期"])
        if missing:
            return {
                "slot": "growth_inputs",
                "question": "请补充增长率的统计指标、基期和本期，例如“2023 到 2024 年销售额增长率”。",
                "options": [
                    {"value": "销售额", "label": "指标：销售额"},
                    {"value": "购买数量", "label": "指标：购买数量"},
                    {"value": "客户数量", "label": "指标：客户数量"},
                ],
                "missing": list(dict.fromkeys(missing)),
                "reason": "增长率缺少必要计算参数。",
                "policy": "deterministic_required_slots",
                "semantic_analysis": analysis,
            }

    # Generic count requests need a countable business entity. This catches
    # unseen phrasings without maintaining one full sentence per entity.
    if (COUNT_REQUEST.search(question) and not VAGUE_MONEY.search(question)
            and not analysis["entity_candidates"] and not analysis["metric_candidates"]):
        return {
            "slot": "count_entity",
            "question": "你想统计哪类对象的数量，例如客户、订单、曲目、员工或播放列表？",
            "options": [{"value": item[0], "label": item[1]} for item in
                        (("Customer", "客户"), ("Invoice", "订单"), ("Track", "曲目"),
                         ("Employee", "员工"), ("Playlist", "播放列表"))],
            "reason": "数量问题缺少被统计对象。", "policy": "deterministic_required_slots",
            "semantic_analysis": analysis,
        }

    # Rankings require both a measure and a grouping entity. Superlatives with
    # an explicit entity (for example 消费最高的客户) already satisfy dimension.
    if RANKING.search(question):
        has_dimension = any(word in question for word in DIMENSION_WORDS)
        if not analysis["metric_candidates"] and not EXPLICIT_RANKING_METRIC.search(question) and not PREFERENCE.search(question):
            return {
                "slot": "ranking_metric", "question": "这个排名希望按什么指标计算，例如销售额、购买数量或客户人数？",
                "options": [{"value": "sales_revenue", "label": "销售额"},
                            {"value": "sales_volume", "label": "购买数量"},
                            {"value": "customer_count", "label": "客户人数"}],
                "reason": "排名问题缺少排序指标。", "policy": "deterministic_required_slots",
                "semantic_analysis": analysis,
            }
        if not has_dimension:
            return {
                "slot": "ranking_dimension", "question": "这个排名希望按哪个维度展示，例如国家、区域、客户、音乐类型或艺术家？",
                "options": [{"value": value, "label": value} for value in ("国家", "区域", "客户", "音乐类型", "艺术家")],
                "reason": "排名问题缺少分组维度。", "policy": "deterministic_required_slots",
                "semantic_analysis": analysis,
            }

    # Vague financial nouns are not silently mapped to net sales. A trusted
    # document contract or an explicit metric word resolves this gate.
    if (VAGUE_MONEY.search(question) and not EXPLICIT_FINANCIAL_METRIC.search(question)
            and not analysis["contracts"] and not analysis["metric_candidates"]):
        return {
            "slot": "financial_metric", "question": "你说的金额/流水具体指订单金额、净销售额、退款金额，还是其他业务指标？",
            "options": [{"value": "gross_sales", "label": "订单金额"},
                        {"value": "net_sales", "label": "净销售额"},
                        {"value": "confirmed_refunds", "label": "退款金额"}],
            "reason": "泛化金额词没有唯一业务口径。", "policy": "document_contract_then_clarification",
            "semantic_analysis": analysis,
        }
    return None


def default_time_assumption(question: str, source: str) -> str | None:
    # 年份要认 18/19/20/21 世纪，否则「1900年拉丁销售额」会被误判成"未指定时间"，
    # 回答里就会出现"没有找到…未指定时间，按全部历史记录统计"这种自相矛盾的话。
    if re.search(r"(?:18|19|20|21)\d{2}|全部历史|所有记录|本年|今年|去年|本月|上月|季度|期间|从.+到", question):
        return None
    if source == "Chinook":
        return "未指定时间，按官方 Chinook 当前数据源的全部历史记录统计。"
    if source == "local_demo":
        return "未指定时间，按当前经营样例库中的全部记录统计。"
    return None

