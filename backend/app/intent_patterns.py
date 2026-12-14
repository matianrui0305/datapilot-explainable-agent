"""Composable deterministic semantic slots for common business questions."""

from __future__ import annotations

import re


CUSTOMER = re.compile(r"客户|顾客|消费者|用户|听众|购买者")
CUSTOMER_SPEND = re.compile(r"总消费|消费(?:金额)?|花费|花钱|购买金额|订单金额")
HIGHEST = re.compile(r"最高|最多|最大|第一|首位")
LOWEST = re.compile(r"最低|最少|最小|末位")

COUNTRY_VALUES = {
    "加拿大": "Canada", "美国": "USA", "巴西": "Brazil",
    "法国": "France", "德国": "Germany", "英国": "United Kingdom",
}

# ---- 安全护栏：凡是「句子提到了筛选/属性，但我们没有能力翻译成 SQL」的情况，
# ---- 解析器必须返回 None（让上层按"尚不支持"拒绝），绝不静默丢弃筛选条件。
# ---- 静默丢弃会让"日本客户数量"被答成 59、"拉丁音乐类型销量"被答成 Rock。
UNSUPPORTED_COUNTRY_HINTS = (
    "日本", "韩国", "朝鲜", "印度", "澳大利亚", "新西兰", "意大利", "西班牙",
    "葡萄牙", "荷兰", "比利时", "瑞士", "奥地利", "瑞典", "挪威", "丹麦",
    "芬兰", "波兰", "捷克", "匈牙利", "爱尔兰", "智利", "阿根廷", "墨西哥",
    "俄罗斯", "土耳其", "埃及", "南非", "新加坡", "泰国", "越南", "马来西亚",
    "中国", "台湾", "香港", "澳门",
)

UNSUPPORTED_ATTRIBUTE_HINTS = (
    "年龄", "生日", "出生", "性别", "电话", "邮箱", "地址", "邮编",
    "传真", "薪水", "工资", "薪资", "利润", "成本", "毛利率",
)

# Chinook 的音乐类型：句子里点名了具体类型时，排名计划无法表达类型过滤，交给
# parse_genre_metric；若类型不在支持清单里则由上面的护栏拒绝。
GENRE_HINTS = (
    "摇滚", "拉丁", "金属", "爵士", "古典", "流行", "布鲁斯", "蓝调",
    "雷鬼", "朋克", "灵魂乐", "嘻哈", "电子乐", "另类", "萨尔萨", "桑巴",
    "探戈", "歌剧", "原声带", "喜剧", "戏剧", "民谣", "福音", "有声书",
    "波萨诺瓦", "摇滚乐",
    "rock", "latin", "metal", "jazz", "classical", "pop", "blues",
    "reggae", "punk", "soul", "hip hop", "electronica", "alternative",
    "salsa", "samba", "tango", "opera", "soundtrack", "comedy", "drama",
    "folk", "gospel", "audiobook", "bossa nova",
)

# 中文类型名 → Chinook 里的确切 Name。只能写库里真实存在的值。
# 匹配时按 key 长度倒序，保证「重金属」不会先被「金属」吃掉。
# 支持的国家（中文 → 数据库值），供组合筛选复用
_COUNTRY_VALUES = {
    "美国": "USA", "加拿大": "Canada", "巴西": "Brazil",
    "法国": "France", "德国": "Germany", "英国": "United Kingdom",
}

GENRE_VALUES = {    "另类摇滚": "Alternative & Punk",
    "重金属": "Heavy Metal",
    "电子舞曲": "Electronica/Dance",
    "节奏布鲁斯": "R&B/Soul",
    "嘻哈说唱": "Hip Hop/Rap",
    "轻音乐": "Easy Listening",
    "波萨诺瓦": "Bossa Nova",
    "有声书": "Audiobooks",
    "世界音乐": "World",
    "电视节目": "TV Shows",
    "科学幻想": "Science Fiction",
    "摇滚乐": "Rock",
    "另类": "Alternative",
    "朋克": "Alternative & Punk",
    "摇滚": "Rock",
    "拉丁": "Latin",
    "金属": "Metal",
    "爵士": "Jazz",
    "古典": "Classical",
    "流行": "Pop",
    "布鲁斯": "Blues",
    "蓝调": "Blues",
    "雷鬼": "Reggae",
    "灵魂乐": "R&B/Soul",
    "灵魂": "R&B/Soul",
    "嘻哈": "Hip Hop/Rap",
    "说唱": "Hip Hop/Rap",
    "电子乐": "Electronica/Dance",
    "歌剧": "Opera",
    "原声带": "Soundtrack",
    "原声": "Soundtrack",
    "喜剧": "Comedy",
    "戏剧": "Drama",
    "民谣": "Folk",
    "福音": "Gospel",
    "萨尔萨": "Salsa",
    "桑巴": "Samba",
    "探戈": "Tango",
}


def parse_genre_value(question: str) -> tuple[str, str] | None:
    """把问题里的流派别名解析成 (canonical, surface)，最长别名优先。"""
    compact = re.sub(r"\s+", "", question)
    candidates = [
        (len(alias), canonical, alias)
        for alias, canonical in GENRE_VALUES.items()
        if alias and alias in compact
    ]
    if not candidates:
        return None
    _, canonical, alias = max(candidates, key=lambda item: item[0])
    return canonical, alias


def parse_genre_metric(question: str) -> dict | None:
    """把「具体某个音乐类型的某个指标」解析成可执行的过滤条件。

    「拉丁音乐类型销量是多少」→ {genre: Latin, metric: quantity}
    「哪种音乐类型销量最高」→ None（未指定类型，交给排名计划）
    """
    compact = re.sub(r"\s+", "", question)
    # 注意：不能强制要求出现"音乐"两字，否则「歌剧的销量是多少」这种
    # 直接点名的问法会漏掉。这里改成"要么提到类型词，要么点名了常见类型"。
    if not re.search(r"音乐类型|流派|曲风|音乐|风格", compact):
        if not any(alias in compact for alias in GENRE_VALUES):
            return None
    # 未指定类型（哪种/哪个/什么/各…）→ 不是过滤问题
    if re.search(r"哪种|哪个种?|哪一种?|什么类型|什么流派|什么曲风|各个?音乐类型|每个音乐类型|按音乐类型", compact):
        return None
    genre = None
    for alias in sorted(GENRE_VALUES, key=len, reverse=True):
        if alias in compact:
            genre = (alias, GENRE_VALUES[alias])
            break
    if not genre:
        return None
    if re.search(r"购买客户人数|购买人数|去重客户|客户人数|买过", compact):
        metric = "customer_count"
    elif re.search(r"消费金额|购买金额|销售收入|销售额|收入", compact):
        metric = "revenue"
    elif re.search(r"销量|购买数量|购买量|卖了多少", compact):
        metric = "quantity"
    else:
        return None
    return {"genre": genre[1], "genre_label": genre[0], "metric": metric}


def _mentions(hints: tuple[str, ...], text: str) -> bool:
    lowered = text.lower()
    return any(hint in text or hint in lowered for hint in hints)


def _explicit_year(text: str) -> bool:
    return re.search(r"20\d{2}\s*年?", text) is not None


def parse_customer_count(question: str) -> dict | None:
    """Compose a customer-count request from entity, operation and filter."""
    compact = re.sub(r"\s+", "", question)
    entity = CUSTOMER.search(compact)
    count = re.search(r"数量|有多少|有几个|有几位|多少(?:个|位|名)?|几个|几位", compact)
    if not entity or not count:
        return None
    # Do not steal quantity metrics from a richer music/product analysis.
    if re.search(r"音乐类型|流派|曲风|购买数量|销量|购买量", compact):
        return None
    # 点了我们不支持的国家：拒绝，不要退化成"全库客户数"
    if _mentions(UNSUPPORTED_COUNTRY_HINTS, compact):
        return None
    # 问了客户身上不存在的属性（年龄/生日/工资…）：拒绝，不要退化成"客户数"
    if _mentions(UNSUPPORTED_ATTRIBUTE_HINTS, compact):
        return None
    # 点名了具体音乐类型：拒绝（当前客户数计划无法表达类型过滤）
    if _mentions(GENRE_HINTS, compact):
        return None
    # 问的是"消费额/花费"而不是"人数"：交给客户消费路径或开放式澄清，
    # 不要退化成客户数量（曾出现"客户消费额是多少"被判成 customer_count）。
    if CUSTOMER_SPEND.search(compact):
        return None
    # 要按国家分组（各个国家/每个国家/分国家…）：客户数计划只能给全库总数，
    # 放行会静默丢掉"按国家"这个维度。
    if re.search(r"各个?国家|每个国家|各国|分国家|按国家|各个?地区|每个地区", compact):
        return None
    country = next(((cn, value) for cn, value in COUNTRY_VALUES.items() if cn in compact), None)
    return {
        "entity": "customer", "entity_surface": entity.group(0),
        "operation": "count", "operator_surface": count.group(0),
        "country": country[1] if country else None,
        "country_surface": country[0] if country else None,
    }


def parse_customer_spend_ranking(question: str) -> dict | None:
    """Compose entity, metric and operator instead of matching a whole sentence."""
    entity = CUSTOMER.search(question)
    metric = CUSTOMER_SPEND.search(question)
    descending = HIGHEST.search(question)
    ascending = LOWEST.search(question)
    if not entity or not metric or (not descending and not ascending):
        return None
    # 「2025年消费最高的客户是谁」：top_customer 的计划无法表达年份过滤，
    # 若放行会被语义校验拒绝（原来直接 500）——这里明确拒绝，交给"尚不支持"。
    if _explicit_year(question):
        return None
    direction = "ascending" if ascending and not descending else "descending"
    operator = ascending.group(0) if direction == "ascending" else descending.group(0)
    return {
        "entity": "customer", "entity_surface": entity.group(0),
        "metric": "total_spend", "metric_surface": metric.group(0),
        "operation": "ranking", "operator_surface": operator,
        "direction": direction, "limit": 1,
        "time_scope": "all_history_unless_explicit",
    }


def is_top_customer(question: str) -> bool:
    """Compatibility predicate for the controlled-question boundary."""
    return parse_customer_spend_ranking(question) is not None


def parse_music_analysis(question: str) -> dict | None:
    """Compose source, filter, metric, dimension and ranking for music sales."""
    if not re.search(r"音乐类型|流派|曲风", question):
        return None
    # 点了我们不支持的国家：拒绝（否则会答成"全库音乐类型排名"）
    if _mentions(UNSUPPORTED_COUNTRY_HINTS, question):
        return None
    # 点名了具体音乐类型，但本计划只产出"全类型排名"——会答成 Rock。
    # 除非句子本身是"哪种/哪个/什么"这种未指定类型的问法。
    if not re.search(r"哪种|哪一个?种?|什么类型|什么流派|什么曲风", question):
        if _mentions(GENRE_HINTS, question):
            return None
    country = next(((cn, value) for cn, value in COUNTRY_VALUES.items() if cn in question), None)
    if re.search(r"购买客户人数|购买人数|去重客户|客户人数", question):
        metric = "customer_count"
    elif re.search(r"消费金额|购买金额|销售收入|销售额", question):
        metric = "revenue"
    elif re.search(r"销量|购买数量|购买量", question):
        metric = "quantity"
    else:
        return None
    top_match = re.search(r"前\s*([一二三四五六七八九十\d]+)", question)
    chinese = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}
    if top_match:
        limit = int(top_match.group(1)) if top_match.group(1).isdigit() else chinese.get(top_match.group(1), 1)
    elif re.search(r"各|分别|所有|全部", question):
        # "各音乐类型销售额排名" 要返回全部类型；LIMIT 1 只会回 Rock。
        limit = 50
    else:
        limit = 1
    return {
        "entity": "genre", "dimension": "Genre.Name", "metric": metric,
        "country": country[1] if country else None, "country_surface": country[0] if country else None,
        "operation": "ranking", "direction": "descending", "limit": limit,
        "include_ties": metric == "customer_count" and limit == 1,
    }


# ---------------------------------------------------------------------------
# 通用查询形态解析：时间序列 / 计数 / 排行 / 组合筛选。
# 这些都属于同一个根因——问题里的维度或筛选没被计划表达。补齐后不必靠
# "澄清"或"拒绝"兜底。
# ---------------------------------------------------------------------------
MONTH_HINTS = ("每月", "按月", "月度", "每个月", "各月", "逐月", "月度趋势")


def parse_monthly_revenue(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not any(hint in compact for hint in MONTH_HINTS):
        return None
    if not re.search(r"销售额|收入", compact):
        return None
    year = re.search(r"((?:18|19|20|21)\d{2})\s*年", compact)
    return {"metric": "revenue", "year": year.group(1) if year else None}


def parse_best_year(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"哪一年|哪年|哪个月份|哪个月", compact):
        return None
    if not re.search(r"销售额|收入", compact):
        return None
    return {"metric": "revenue"}


def parse_total_quantity(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if re.search(r"每|各|平均", compact):
        return None
    if not re.search(r"卖出|售出", compact):
        return None
    if not re.search(r"多少首|几首|数量", compact):
        return None
    return {"metric": "quantity"}


def parse_genre_track_count(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"音乐类型|流派|曲风", compact):
        return None
    if re.search(r"哪种|哪个", compact):
        return None
    if not re.search(r"多少首歌|几首歌|多少首|曲目数量", compact):
        return None
    return {"dimension": "genre"}


def parse_avg_tracks_per_invoice(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if "平均" not in compact:
        return None
    if not re.search(r"每张订单|每单|每笔订单|一单", compact):
        return None
    if not re.search(r"几首|多少首|曲目", compact):
        return None
    return {"metric": "tracks_per_invoice"}


def parse_customers_per_country(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"各(?:个)?国家|每个国家|各国|按国家|分国家|各(?:个)?地区", compact):
        return None
    if not CUSTOMER.search(compact):
        return None
    if not re.search(r"多少|数量|几个|几位|排名", compact):
        return None
    return {"dimension": "country", "metric": "customer_count"}


def parse_customer_spend_list(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"每个客户|各客户|每位客户", compact):
        return None
    if not CUSTOMER_SPEND.search(compact):
        return None
    return {"metric": "customer_spend"}


# ---------------------------------------------------------------------------
# 艺术家 / 专辑作为筛选条件（实体值来自数据库词典，不允许模型虚构）
# ---------------------------------------------------------------------------
def _metric_from_words(compact: str) -> str | None:
    if re.search(r"销售额|收入|金额|收入额|销售收入", compact):
        return "revenue"
    if re.search(r"销量|卖了多少|数量", compact):
        return "quantity"
    return None


def parse_artist_metric(question: str) -> dict | None:
    from .dimension_dict import match
    compact = re.sub(r"\s+", "", question)
    metric = _metric_from_words(compact)
    if not metric:
        return None
    artist = match("artist", question)
    if not artist:
        return None
    year = re.search(r"((?:18|19|20|21)\d{2})\s*年", compact)
    country = next((value for cn, value in _COUNTRY_VALUES.items() if cn in compact), None)
    return {"artist": artist, "metric": metric,
            "year": year.group(1) if year else None, "country": country}


def parse_album_metric(question: str) -> dict | None:
    from .dimension_dict import match
    compact = re.sub(r"\s+", "", question)
    metric = _metric_from_words(compact)
    if not metric:
        return None
    album = match("album", question)
    if not album:
        return None
    year = re.search(r"((?:18|19|20|21)\d{2})\s*年", compact)
    return {"album": album, "metric": metric, "year": year.group(1) if year else None}


# 实体计数：把「有多少张专辑」这类直接问数量的句式映射到实体表。
# 顺序很重要——"歌手"含"歌"，所以艺术家必须排在歌曲前面；歌曲只认
# 歌曲/曲目/单曲，不认单独的"歌"。
_ENTITY_COUNTS = (
    (("艺术家", "歌手", "艺人"), "Artist", "位"),
    (("专辑", "唱片"), "Album", "张"),
    (("发票", "账单", "收据"), "Invoice", "张"),
    (("歌曲", "曲目", "单曲", "首歌", "首曲", "首单曲"), "Track", "首"),
    (("员工", "雇员", "职员"), "Employee", "位"),
    (("播放列表", "歌单"), "Playlist", "个"),
    # 放在最后：避免"音乐类型有多少首歌"被当成类型计数（那种由排名计划处理）
    (("音乐类型", "流派", "曲风"), "Genre", "个"),
)


def parse_entity_count(question: str) -> dict | None:
    """「有多少张专辑」「员工一共有几个人」→ 直接数是哪张表。"""
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"多少|几", compact):
        return None
    if re.search(r"每(?:个|种|位|张)|各(?:个|种|类)|平均|排名|最高|最多|最低|最少", compact):
        return None
    # 句子里带指标词或点名了具体类型时，不是"数实体"，交给指标/排名计划
    if re.search(r"销量|销售额|收入|金额|卖出|卖得|最贵|最便宜", compact):
        return None
    if any(alias in compact for alias in GENRE_VALUES):
        return None
    for aliases, table, unit in _ENTITY_COUNTS:
        for alias in aliases:
            if alias in compact:
                return {"table": table, "unit": unit, "label": alias}
    return None


def parse_top_country_sales(question: str) -> dict | None:
    """「销售额最高的国家是哪个」「哪个国家表现最好」→ 国家排名第一名。

    说明：口语里的"表现最好"没有指明指标。这里按销售额计算，
    并在答案里明确写出"按销售额计算"——既不反问一轮，也不做隐性假设。
    """
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"国家|国|地区", compact):
        return None
    explicit = bool(re.search(r"销售额|销售收入|收入|金额", compact))
    vague = bool(re.search(r"表现|业绩|卖得|做得", compact))
    customer = bool(re.search(r"客户|听众|用户", compact))
    orders = bool(re.search(r"订单|发票|下单", compact))
    if not (explicit or vague or customer or orders):
        return None
    best = bool(re.search(r"最高|最多|最大|第一|首位|最好|最佳|最强|最厉害", compact))
    worst = bool(re.search(r"最低|最少|最小|最差|垫底|倒数", compact))
    if not (best or worst):
        return None
    if customer and not explicit:
        metric = "customer_count"
    elif orders and not explicit:
        metric = "invoice_count"
    else:
        metric = "revenue"
    return {"metric": metric, "dimension": "country",
            "assumed": bool((vague or customer or orders) and not explicit),
            "order": "asc" if worst else "desc"}


# ---------------------------------------------------------------------------
# 增长率：必须同时具备指标与两个可比较期间，否则交给澄清策略补槽。
# ---------------------------------------------------------------------------
def parse_growth_rate(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    if not re.search(r"增长率|增速|同比|环比", compact):
        return None
    years = re.findall(r"((?:18|19|20|21)\d{2})\s*年?", compact)
    if len(years) >= 2:
        base_year, current_year = years[0], years[1]
        if base_year == current_year:
            return None
    elif len(years) == 1 and re.search(r"同比", compact):
        current_year = years[0]
        base_year = str(int(current_year) - 1)
    else:
        # 只给单期且不是同比，或缺期间：由 clarification_policy 继续追问。
        return None
    if re.search(r"客户(?:数量|数)|购买客户", compact):
        metric = "customer_count"
    elif re.search(r"销量|卖出|售出", compact):
        metric = "quantity"
    elif re.search(r"销售额|收入|营收", compact):
        metric = "revenue"
    else:
        return None
    return {"metric": metric, "base_year": base_year, "current_year": current_year}


# ---------------------------------------------------------------------------
# 二维流向：桑基图需要「来源 -> 去向 -> 数值」三个字段。
# 只认国家/年份 × 音乐类型这组明确维度，避免把普通排行误判成流向。
# ---------------------------------------------------------------------------
def parse_flow_matrix(question: str) -> dict | None:
    compact = re.sub(r"\s+", "", question)
    has_genre = bool(re.search(r"音乐类型|流派|曲风", compact))
    if not has_genre:
        return None

    if re.search(r"各国家|各国|每个国家|按国家", compact):
        source = "country"
    elif re.search(r"各年份|各年|每年|按年|逐年", compact):
        source = "year"
    else:
        return None

    if re.search(r"购买客户人数|购买人数|去重客户|客户人数", compact):
        metric = "customer_count"
    elif re.search(r"消费金额|购买金额|销售收入|销售额", compact):
        metric = "revenue"
    elif re.search(r"销量|购买数量|购买量", compact):
        metric = "quantity"
    else:
        return None

    # 明确的双维意图词；单纯"各音乐类型排名"不满足（没有来源维度）。
    if not re.search(r"分布|流向|构成|占比|分别|各自", compact):
        return None
    return {"source": source, "target": "genre", "metric": metric}
