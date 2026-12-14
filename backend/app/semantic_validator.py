"""Semantic contract checks between extracted question elements and SQL plans."""

from __future__ import annotations

from .query_constraints import validate_constraint_binding


class PlanSemanticError(ValueError):
    pass


INTENT_METRICS = {
    "net_sales": {"net_sales"},
    "regional_ranking": {"net_sales"},
    "refund_total": {"refund"},
    "customer_count": {"customer_count"},
    "invoice_count": {"order_count"},
    "average_invoice": {"average_order"},
    "top_genre": {"sales_volume"},
    "genre_revenue": {"net_sales"},
    "top_artist": {"sales_volume"},
    "top_album": {"sales_volume"},
    "country_sales": {"net_sales"},
    "store_revenue": {"net_sales"},
    "country_customer_count": {"customer_count"},
    "country_revenue": {"net_sales"},
    "top_customer": {"customer_spend"},
    "genre_quantity_value": {"sales_volume"},
    "genre_revenue_value": {"net_sales"},
    "genre_customer_count_value": {"customer_count"},
    "monthly_revenue_series": {"net_sales"},
    "best_year_revenue": {"net_sales"},
    "total_quantity": set(),
    "genre_track_count_series": set(),
    "avg_tracks_per_invoice": set(),
    "country_customer_count_series": {"customer_count"},
    "customer_spend_series": {"customer_spend"},
    "album_quantity_series": {"sales_volume"},
    "artist_quantity_series": {"sales_volume"},
    "artist_quantity_value": {"sales_volume"},
    "artist_revenue_value": {"net_sales"},
    "album_quantity_value": {"sales_volume"},
    "album_revenue_value": {"net_sales"},
    "top_country_sales": {"net_sales"},
    "growth_rate": {"net_sales", "sales_volume", "customer_count"},
    "top_country_customer_count": {"customer_count"},
    "top_country_invoice_count": {"order_count"},
    "track_price_extreme": set(),
    "entity_count_album": set(), "entity_count_invoice": set(),
    "entity_count_track": set(), "entity_count_employee": set(),
    "entity_count_playlist": set(), "entity_count_artist": set(),
    "entity_count_genre": set(),
}
RANKING_INTENTS = {"regional_ranking", "country_sales", "genre_revenue", "top_genre", "top_artist", "top_album", "top_customer", "best_year_revenue", "country_customer_count_series", "album_quantity_series", "artist_quantity_series", "top_country_sales", "top_country_customer_count", "top_country_invoice_count"}


def validate_plan(elements: list[dict], sql_plan) -> dict:
    checks: list[dict[str, str]] = []
    errors: list[str] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "status": "passed" if passed else "failed", "detail": detail})
        if not passed:
            errors.append(detail)

    years = {item["value"] for item in elements if item["kind"] == "time" and item["canonical"] == "year"}
    if sql_plan.intent == "growth_rate":
        # 增长率有两个期间参数，不能套用单 year 参数的检查。
        bound_periods = {str(value) for value in sql_plan.params.values()}
        for year in years:
            check("time_filter", year in bound_periods,
                  f"年份 {year} 必须作为比较期间进入 SQL 参数")
    else:
        for year in years:
            check("time_filter", str(sql_plan.params.get("year")) == year, f"年份 {year} 必须进入 SQL 参数")

    regions = {item["value"].split("=", 1)[1] for item in elements if item["kind"] == "filter" and item["canonical"].startswith("region=")}
    for region in regions:
        check("region_filter", sql_plan.params.get("region") == region, f"区域 {region} 必须进入 SQL 参数")

    countries = {item["value"].split("=", 1)[1] for item in elements if item["kind"] == "filter" and item["canonical"].startswith("country=")}
    for country in countries:
        check("country_filter", sql_plan.params.get("country") == country, f"国家 {country} 必须进入 SQL 参数")

    genres = {item["value"].split("=", 1)[1] for item in elements if item["kind"] == "filter" and item["canonical"].startswith("genre=")}
    for genre in genres:
        check("genre_filter", sql_plan.params.get("genre") == genre, f"音乐类型 {genre} 必须进入 SQL 参数")

    metrics = {item["canonical"] for item in elements if item["kind"] == "metric"}
    expected_metrics = INTENT_METRICS.get(sql_plan.intent, set())
    if sql_plan.intent == "genre_quantity_ranking":
        expected_metrics = {"sales_volume"}
    elif sql_plan.intent == "genre_revenue_ranking":
        expected_metrics = {"net_sales", "sales_revenue", "customer_spend"}
    elif sql_plan.intent == "genre_customer_count_ranking":
        expected_metrics = {"customer_count"}
    if metrics and expected_metrics:
        check("metric_alignment", bool(metrics & expected_metrics), f"识别指标 {sorted(metrics)} 必须与意图 {sql_plan.intent} 对齐")

    wants_ranking = any(item["kind"] == "operation" and item["canonical"] == "ranking" for item in elements)
    if wants_ranking:
        check("ranking_operation", sql_plan.intent in RANKING_INTENTS or sql_plan.intent.endswith("_ranking"), "排名或最高值问题必须使用排序类查询意图")

    check("parameterization", not regions or ":region" in sql_plan.sql, "区域筛选必须使用命名参数")
    if sql_plan.intent == "growth_rate":
        check("parameterization", ":base_year" in sql_plan.sql and ":current_year" in sql_plan.sql,
              "增长率基期/本期必须使用命名参数")
    else:
        check("parameterization", not years or ":year" in sql_plan.sql, "年份筛选必须使用命名参数")
    check("parameterization", not countries or ":country" in sql_plan.sql, "国家筛选必须使用命名参数")
    check("parameterization", not genres or ":genre" in sql_plan.sql, "音乐类型筛选必须使用命名参数")
    explicit_constraints = sql_plan.semantic_slots.get("explicit_constraints", []) if getattr(sql_plan, "semantic_slots", None) else []
    if explicit_constraints:
        try:
            checks.extend(validate_constraint_binding(explicit_constraints, sql_plan.sql, sql_plan.params))
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        raise PlanSemanticError("；".join(errors))
    return {"status": "passed", "checks": checks, "checked_elements": len(elements)}
