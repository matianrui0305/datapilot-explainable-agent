"""计划覆盖率检查：问题里断言过的筛选/维度，必须真的进了 SQL 或参数。

这是"新增查询能力不会带来新问题"的机器可验证不变量：
不依赖"我加的解析器对不对"，而是运行期保证"没被表达的东西一律不许放行"。
"""
from __future__ import annotations

import re

from .intent_patterns import GENRE_VALUES

COUNTRIES = {
    "美国": "USA", "加拿大": "Canada", "巴西": "Brazil",
    "法国": "France", "德国": "Germany", "英国": "United Kingdom",
}
REGIONS = ("华东", "华南", "华北")

# 中文维度名 → SQL 列名（用于判断 GROUP BY 是否覆盖该维度）
DIMENSION_COLUMNS = {
    "国家": "Country",
    "区域": "region",
    "客户": "CustomerId",
    "音乐类型": "GenreId",
    "艺术家": "ArtistId",
    "专辑": "AlbumId",
    "曲目": "TrackId",
    "员工": "EmployeeId",
    "播放列表": "PlaylistId",
}


def asserted(question: str) -> dict[str, set]:
    """问题里断言了哪些会影响结果的条件。"""
    compact = re.sub(r"\s+", "", question)
    result = {"countries": set(), "years": set(), "regions": set(),
              "genres": set(), "dims": set(), "artists": set(), "albums": set()}
    try:
        from .dimension_dict import match as _dim_match
        _artist = _dim_match("artist", question)
        if _artist:
            result["artists"].add(_artist)
        _album = _dim_match("album", question)
        # 有的名字既是艺术家又是专辑名（如 Iron Maiden / House Of Pain）。
        # 句子里只出现一次时，按艺术家处理即可，不要额外断言一个没被表达的专辑条件。
        # 注意大小写与空格差异："House Of Pain"（艺术家）vs "House of Pain"（专辑）。
        def _same(a: str | None, b: str | None) -> bool:
            if not a or not b:
                return False
            return "".join(a.split()).casefold() == "".join(b.split()).casefold()

        if _album and not _same(_album, _artist):
            result["albums"].add(_album)
    except Exception:  # noqa: BLE001 - 词典不可用时不阻断查询
        pass
    for cn, value in COUNTRIES.items():
        if cn in compact:
            result["countries"].add(value)
    for year in re.findall(r"((?:18|19|20|21)\d{2})\s*年", compact):
        result["years"].add(year)
    for region in REGIONS:
        if region in compact:
            result["regions"].add(region)
    for alias in sorted(GENRE_VALUES, key=len, reverse=True):
        if alias in compact:
            result["genres"].add(GENRE_VALUES[alias])
            break
    for dim in DIMENSION_COLUMNS:
        # 「有多少个艺术家」是在数这个实体本身，不是在按它分组；
        # 这种纯计数不应该要求 SQL 里出现 GROUP BY。
        if re.search(r"多少|几", compact) and not re.search(r"每(?:个|种|位|张)|各(?:个|种|类)|按", compact):
            continue
        if re.search(rf"各(?:个)?{dim}|每个{dim}|按{dim}|所有{dim}"
                     rf"|哪(?:个|些|一种|几种|一类)?{dim}|哪种{dim}|什么{dim}", compact):
            result["dims"].add(dim)
    return result


def consumed(sql_plan) -> dict[str, set]:
    """这条计划实际表达了哪些条件。"""
    sql = (getattr(sql_plan, "sql", "") or "").lower()
    params = getattr(sql_plan, "params", None) or {}
    slots = getattr(sql_plan, "semantic_slots", None) or {}
    result = {"countries": set(), "years": set(), "regions": set(),
              "genres": set(), "dims": set(), "artists": set(), "albums": set()}

    def note(key: str, value) -> None:
        if value in (None, ""):
            return
        bucket = {"country": "countries", "year": "years", "region": "regions",
                  "genre": "genres", "artist": "artists", "album": "albums"}.get(key)
        if bucket:
            result[bucket].add(str(value))

    for key in ("country", "year", "region", "genre", "artist", "album"):
        note(key, params.get(key))
        note(key, slots.get(key))
    # 增长率计划用 base_year/current_year 两个参数表达两个期间。
    for key, value in params.items():
        if key.endswith("year"):
            note("year", value)
    note("year", slots.get("base_year"))
    note("year", slots.get("current_year"))

    has_group_by = "group by" in sql
    for dim, column in DIMENSION_COLUMNS.items():
        if has_group_by and column.lower() in sql:
            result["dims"].add(dim)
    return result


def missing(question: str, sql_plan) -> list[str]:
    """返回"被断言但没被表达"的清单；空表示计划覆盖完整。"""
    want = asserted(question)
    got = consumed(sql_plan)
    out: list[str] = []
    for key in ("countries", "years", "regions", "genres", "artists", "albums"):
        for value in sorted(want[key] - got[key]):
            out.append(f"{key}:{value}")
    for value in sorted(want["dims"] - got["dims"]):
        out.append(f"dim:{value}")
    return out


# 同一个国家/区域在 SQL 里可能被写成别的形式；比对时都要认，
# 否则会把"模型写法不同"误判成"条件被丢掉"。
_VALUE_ALIASES = {
    "USA": ("USA", "US", "United States", "America"),
    "United Kingdom": ("United Kingdom", "UK", "Great Britain"),
}


def _appears(value: str, blob: str) -> bool:
    for alias in _VALUE_ALIASES.get(value, (value,)):
        if alias.lower() in blob.lower():
            return True
    return False


def missing_by_value(question: str, sql: str, params: dict) -> list[str]:
    """开放路径版覆盖率：按**参数值 / SQL 文本**核对，而不是按参数名。

    开放路径的参数名由模型自己起（:c0、:y…），按名字对不上，只能按值核对。
    返回值只用于**观测**：调用方可以只记录、不拒绝，避免误拒正常问句。
    """
    want = asserted(question)
    blob = (sql or "") + " " + " ".join(str(v) for v in (params or {}).values())
    out: list[str] = []
    for key in ("countries", "years", "regions", "genres", "artists", "albums"):
        for value in sorted(want.get(key, set())):
            if not _appears(str(value), blob):
                out.append(f"{key}:{value}")
    return out

