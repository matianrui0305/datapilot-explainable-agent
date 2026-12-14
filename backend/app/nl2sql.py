from dataclasses import dataclass, field
import re
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from .sql_guard import validate_readonly_sql
from .query_constraints import extract_constraints
from .intent_patterns import (
    parse_customer_spend_ranking, parse_music_analysis, parse_customer_count,
    parse_genre_metric, parse_monthly_revenue, parse_best_year, parse_total_quantity,
    parse_genre_track_count, parse_avg_tracks_per_invoice,
    parse_customers_per_country, parse_customer_spend_list,
    parse_artist_metric, parse_album_metric,
    parse_entity_count, parse_top_country_sales,
    parse_growth_rate, parse_flow_matrix,
)

REGIONS = ("华东", "华南", "华北")
COUNTRIES = {
    "美国": "USA", "加拿大": "Canada", "巴西": "Brazil",
    "法国": "France", "德国": "Germany", "英国": "United Kingdom",
}

@dataclass
class SqlPlan:
    sql: str
    params: dict
    intent: str
    answer_template: str
    execution_info: dict = field(default_factory=dict)
    semantic_slots: dict = field(default_factory=dict)


def prepare_sql(sql: str, dialect: str) -> tuple[str, dict]:
    """Apply deterministic dialect repairs, then enforce the read-only guard."""
    prepared = sql
    repairs: list[str] = []
    if dialect == "postgresql" and "strftime('%Y', order_date)" in prepared:
        prepared = prepared.replace("strftime('%Y', order_date)", "CAST(EXTRACT(YEAR FROM order_date) AS TEXT)")
        repairs.append("SQLite strftime → PostgreSQL EXTRACT")
    elif dialect == "sqlite" and "EXTRACT(YEAR FROM order_date)" in prepared:
        prepared = prepared.replace("CAST(EXTRACT(YEAR FROM order_date) AS TEXT)", "strftime('%Y', order_date)")
        repairs.append("PostgreSQL EXTRACT → SQLite strftime")
    validate_readonly_sql(prepared)
    return prepared, {"status": "passed", "read_only": True, "dialect": dialect, "repaired": bool(repairs), "repairs": repairs}


def repair_after_execution_error(sql: str, dialect: str, error: Exception) -> tuple[str, str] | None:
    """Return one allow-listed dialect repair; never invent SQL from an error."""
    message = str(error).lower()
    if dialect == "sqlite" and "date_part" in sql.lower() and "date_part" in message:
        repaired = re.sub(
            r"DATE_PART\(\s*'year'\s*,\s*order_date\s*\)",
            "CAST(strftime('%Y', order_date) AS INTEGER)", sql, flags=re.IGNORECASE,
        )
        if repaired != sql:
            return repaired, "SQLite DATE_PART → strftime"
    if dialect == "postgresql" and "strftime" in sql.lower() and "strftime" in message:
        repaired = sql.replace("strftime('%Y', order_date)", "CAST(EXTRACT(YEAR FROM order_date) AS TEXT)")
        if repaired != sql:
            return repaired, "PostgreSQL strftime → EXTRACT"
    return None

def _plan_core(question: str) -> SqlPlan:
    growth = parse_growth_rate(question)
    if growth:
        if growth["metric"] == "revenue":
            expression = 'ROUND(SUM("Total"), 2)'
            joins = ''
        elif growth["metric"] == "quantity":
            expression = 'ROUND(SUM(il."Quantity"), 0)'
            joins = ' JOIN "InvoiceLine" il ON i."InvoiceId" = il."InvoiceId"'
        else:
            expression = 'COUNT(DISTINCT "CustomerId")'
            joins = ''
        sql = (f'SELECT strftime(\'%Y\', i."InvoiceDate") AS year, {expression} AS value '
               f'FROM "Invoice" i{joins} '
               'WHERE strftime(\'%Y\', i."InvoiceDate") IN (:base_year, :current_year) '
               'GROUP BY year ORDER BY year')
        label = {"revenue": "销售额", "quantity": "销量", "customer_count": "客户数量"}[growth["metric"]]
        return SqlPlan(
            sql, {"base_year": growth["base_year"], "current_year": growth["current_year"]},
            "growth_rate",
            f"{growth['base_year']} 到 {growth['current_year']} 年{label}增长率为 {{value}}%。",
            semantic_slots={**growth, "metric": growth["metric"]},
        )
    flow = parse_flow_matrix(question)
    if flow:
        source_expr = 'c."Country"' if flow["source"] == "country" else 'strftime(\'%Y\', i."InvoiceDate")'
        if flow["metric"] == "quantity":
            expression, alias = 'SUM(il."Quantity")', "quantity"
        elif flow["metric"] == "customer_count":
            expression, alias = 'COUNT(DISTINCT c."CustomerId")', "customer_count"
        else:
            expression, alias = 'ROUND(SUM(il."UnitPrice" * il."Quantity"), 2)', "revenue"
        sql = (f'SELECT {source_expr} AS {flow["source"]}, g."Name" AS genre, '
               f'{expression} AS {alias} '
               'FROM "InvoiceLine" il JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId" '
               'JOIN "Customer" c ON i."CustomerId" = c."CustomerId" '
               'JOIN "Track" t ON il."TrackId" = t."TrackId" '
               'JOIN "Genre" g ON t."GenreId" = g."GenreId" '
               f'GROUP BY {source_expr}, g."GenreId", g."Name" ORDER BY {alias} DESC')
        label = {"revenue": "销售额", "quantity": "销量", "customer_count": "客户数"}[flow["metric"]]
        return SqlPlan(sql, {}, f'{flow["source"]}_genre_flow',
                       f'各{"国家" if flow["source"] == "country" else "年份"}各音乐类型的{label}分布：{{count}}。',
                       semantic_slots={**flow, "dimension": "Genre.Name"})
    country_cn = next((name for name in COUNTRIES if name in question), None)
    music_analysis = parse_music_analysis(question)
    customer_count = parse_customer_count(question)
    customer_word = re.search(r"客户|顾客|消费者|用户|听众|购买者", question)
    if customer_count and customer_count["country"]:
        return SqlPlan(
            'SELECT COUNT(*) AS value FROM "Customer" WHERE "Country" = :country',
            {"country": customer_count["country"]}, "country_customer_count",
            f"{customer_count['country_surface']}客户数量为 {{value}}。",
            semantic_slots=customer_count,
        )
    year_store = re.search(r"(20\d{2})\s*年?\s*Chinook音乐商店(?:的)?销售额", question, re.I)
    if year_store:
        return SqlPlan(
            'SELECT ROUND(SUM("Total"), 2) AS value FROM "Invoice" WHERE strftime(\'%Y\', "InvoiceDate") = :year',
            {"year": year_store.group(1)}, "store_revenue", f"Chinook音乐商店{year_store.group(1)}年销售额为 {{value}}。",
            semantic_slots={"metric":"sales_revenue","time":year_store.group(1),"source":"Chinook"},
        )
    # 注意：如果句子里还点名了音乐类型，必须交给下面的类型过滤分支，
    # 否则「加拿大客户购买拉丁音乐的销售额」会被这条只按国家过滤的计划
    # 抢走，静默丢掉「拉丁」。
    if (country_cn and ("销售额" in question or "收入" in question)
            and parse_genre_metric(question) is None):
        return SqlPlan(
            'SELECT ROUND(SUM(i."Total"), 2) AS value FROM "Customer" c JOIN "Invoice" i ON c."CustomerId" = i."CustomerId" WHERE c."Country" = :country',
            {"country": COUNTRIES[country_cn]}, "country_revenue",
            f"{country_cn}全部历史销售额为 {{value}}。",
        )
    if "音乐商店" in question and ("总销售额" in question or "总收入" in question):
        return SqlPlan('SELECT ROUND(SUM("Total"), 2) AS value FROM "Invoice"', {}, "store_revenue", "音乐商店全部历史销售额为 {value}。")
    # 注意顺序：平均订单/客单价必须放在「订单 + 数量/多少」之前，
    # 否则「音乐商店平均订单金额是多少」会先命中「订单+多少」被判成订单数量
    # （原顺序下这一分支是死代码，会一路走到语义校验失败）。
    if "平均订单" in question or "客单价" in question:
        return SqlPlan('SELECT ROUND(AVG("Total"), 2) AS value FROM "Invoice"', {}, "average_invoice", "音乐商店平均订单金额为 {value}。")
    # 「平均每张订单有多少首曲目」同时命中「订单 + 多少」，必须在订单计数
    # 分支之前交给专用解析器，否则会被答成订单张数（412）。
    avg_tracks = parse_avg_tracks_per_invoice(question)
    if avg_tracks:
        sql = ('SELECT ROUND(1.0 * COUNT(*) / COUNT(DISTINCT il."InvoiceId"), 2) AS value '
               'FROM "InvoiceLine" il')
        return SqlPlan(sql, {}, "avg_tracks_per_invoice",
                       "平均每张订单 {value} 首曲目。",
                       semantic_slots={"metric": "tracks_per_invoice"})
    if "订单" in question and ("数量" in question or "多少" in question):
        return SqlPlan('SELECT COUNT(*) AS value FROM "Invoice"', {}, "invoice_count", "音乐商店共有 {value} 张订单。")
    if customer_count:
        return SqlPlan('SELECT COUNT(*) AS value FROM "Customer"', {}, "customer_count", "当前客户数量为 {value}。", semantic_slots=customer_count)
    customer_spend = None if music_analysis else parse_customer_spend_ranking(question)
    if customer_spend:
        order = "ASC" if customer_spend["direction"] == "ascending" else "DESC"
        label = "最低" if order == "ASC" else "最高"
        return SqlPlan(
            "SELECT c.CustomerId AS customer_id, c.FirstName || ' ' || c.LastName AS customer, "
            "ROUND(SUM(i.Total), 2) AS total FROM Customer c JOIN Invoice i ON c.CustomerId = i.CustomerId "
            f"GROUP BY c.CustomerId, c.FirstName, c.LastName ORDER BY total {order}, c.CustomerId LIMIT 1",
            {}, "top_customer", f"消费金额{label}的客户是 {{value}}。",
            semantic_slots=customer_spend,
        )
    # ---- 时间序列 / 计数 / 排行 / 组合筛选（补齐"维度没被表达"的根因）----
    monthly = parse_monthly_revenue(question)
    if monthly:
        where = ' WHERE strftime("%Y", i."InvoiceDate") = :year' if monthly["year"] else ''
        params = {"year": monthly["year"]} if monthly["year"] else {}
        sql = ('SELECT strftime("%Y-%m", i."InvoiceDate") AS month, '
               'ROUND(SUM(i."Total"), 2) AS revenue FROM "Invoice" i'
               + where + ' GROUP BY month ORDER BY month')
        return SqlPlan(sql, params, "monthly_revenue_series",
                       "按月销售额（{count} 个月）：{rows}",
                       semantic_slots={"metric": "revenue",
                                       **({"year": monthly["year"]} if monthly["year"] else {})})

    best_year = parse_best_year(question)
    if best_year:
        sql = ('SELECT strftime("%Y", i."InvoiceDate") AS year, '
               'ROUND(SUM(i."Total"), 2) AS revenue FROM "Invoice" i '
               'GROUP BY year ORDER BY revenue DESC LIMIT 1')
        return SqlPlan(sql, {}, "best_year_revenue",
                       "销售额最高的年份是 {value}。",
                       semantic_slots={"metric": "revenue"})

    total_quantity = parse_total_quantity(question)
    if total_quantity:
        return SqlPlan('SELECT ROUND(SUM(il."Quantity"), 0) AS value FROM "InvoiceLine" il',
                       {}, "total_quantity", "卖出的曲目总数为 {value} 首。",
                       semantic_slots={"metric": "quantity"})

    genre_track_count = parse_genre_track_count(question)
    if genre_track_count:
        sql = ('SELECT g."Name" AS genre, COUNT(t."TrackId") AS track_count '
               'FROM "Track" t JOIN "Genre" g ON t."GenreId" = g."GenreId" '
               'GROUP BY g."GenreId", g."Name" ORDER BY track_count DESC')
        return SqlPlan(sql, {}, "genre_track_count_series",
                       "各音乐类型曲目数（{count} 个类型）：{rows}",
                       semantic_slots={"dimension": "Genre.Name"})

    per_country = parse_customers_per_country(question)
    if per_country:
        sql = ('SELECT "Country" AS country, COUNT(*) AS customer_count FROM "Customer" '
               'GROUP BY "Country" ORDER BY customer_count DESC, "Country"')
        return SqlPlan(sql, {}, "country_customer_count_series",
                       "各国家客户数（{count} 个国家）：{rows}",
                       semantic_slots={"dimension": "Customer.Country",
                                       "metric": "customer_count"})

    spend_list = parse_customer_spend_list(question)
    if spend_list:
        sql = ('SELECT c."FirstName" || \' \' || c."LastName" AS customer, '
               'ROUND(SUM(i."Total"), 2) AS total FROM "Customer" c '
               'JOIN "Invoice" i ON c."CustomerId" = i."CustomerId" '
               'GROUP BY c."CustomerId" ORDER BY total DESC')
        return SqlPlan(sql, {}, "customer_spend_series",
                       "每个客户的消费额（{count} 位）：{rows}",
                       semantic_slots={"metric": "customer_spend"})

    # 「AC/DC的曲目销量」这类：按艺术家/专辑筛选（实体值来自数据库词典）
    artist_metric = parse_artist_metric(question)
    if artist_metric:
        filters, params = ['ar."Name" = :artist'], {"artist": artist_metric["artist"]}
        joins = (' FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                 'JOIN "Album" al ON t."AlbumId" = al."AlbumId" '
                 'JOIN "Artist" ar ON al."ArtistId" = ar."ArtistId"')
        if artist_metric["year"] or artist_metric["country"]:
            joins += ' JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId"'
        if artist_metric["year"]:
            filters.append('strftime("%Y", i."InvoiceDate") = :year')
            params["year"] = artist_metric["year"]
        if artist_metric["country"]:
            joins += ' JOIN "Customer" c ON i."CustomerId" = c."CustomerId"'
            filters.append('c."Country" = :country')
            params["country"] = artist_metric["country"]
        if artist_metric["metric"] == "revenue":
            expression, intent = 'ROUND(SUM(il."UnitPrice" * il."Quantity"), 2)', "artist_revenue_value"
            template = f'艺术家 {artist_metric["artist"]} 的曲目销售金额为 {{value}}。'
        else:
            expression, intent = 'ROUND(SUM(il."Quantity"), 0)', "artist_quantity_value"
            template = f'艺术家 {artist_metric["artist"]} 的曲目销量为 {{value}} 首。'
        sql = (f'SELECT {expression} AS value' + joins +
               ' WHERE ' + ' AND '.join(filters))
        return SqlPlan(sql, params, intent, template,
                       semantic_slots={"dimension": "Artist.Name",
                                       "metric": artist_metric["metric"],
                                       "entity": artist_metric["artist"]})
    album_metric = parse_album_metric(question)
    if album_metric:
        filters, params = ['al."Title" = :album'], {"album": album_metric["album"]}
        joins = (' FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                 'JOIN "Album" al ON t."AlbumId" = al."AlbumId"')
        if album_metric["year"]:
            joins += ' JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId"'
            filters.append('strftime("%Y", i."InvoiceDate") = :year')
            params["year"] = album_metric["year"]
        if album_metric["metric"] == "revenue":
            expression, intent = 'ROUND(SUM(il."UnitPrice" * il."Quantity"), 2)', "album_revenue_value"
            template = f'专辑《{album_metric["album"]}》的曲目销售金额为 {{value}}。'
        else:
            expression, intent = 'ROUND(SUM(il."Quantity"), 0)', "album_quantity_value"
            template = f'专辑《{album_metric["album"]}》的曲目销量为 {{value}} 首。'
        sql = (f'SELECT {expression} AS value' + joins +
               ' WHERE ' + ' AND '.join(filters))
        return SqlPlan(sql, params, intent, template,
                       semantic_slots={"dimension": "Album.Title",
                                       "metric": album_metric["metric"],
                                       "entity": album_metric["album"]})

    # 「最贵的曲目多少钱」「最便宜的曲目」这类单值极值
    compact_price = re.sub(r"\s+", "", question)
    if re.search(r"最贵|最便宜|价格最高|价格最低", compact_price) and re.search(r"曲目|歌曲|单曲|歌", compact_price):
        cheapest = bool(re.search(r"最便宜|价格最低", compact_price))
        label = "最便宜" if cheapest else "最贵"
        return SqlPlan('SELECT MIN("UnitPrice") AS value FROM "Track"' if cheapest
                       else 'SELECT MAX("UnitPrice") AS value FROM "Track"',
                       {}, "track_price_extreme",
                       f'曲目{label}的价格是 {{value}}。',
                       semantic_slots={"metric": "price", "operation": "extremum"})
    # 「销售额最高的国家是哪个」这类自然语序排名
    top_country = parse_top_country_sales(question)
    if top_country:
        order = 'ASC' if top_country.get("order") == "asc" else 'DESC'
        sql = ('SELECT c."Country" AS country, ROUND(SUM(i."Total"), 2) AS total '
               'FROM "Customer" c JOIN "Invoice" i ON c."CustomerId" = i."CustomerId" '
               f'GROUP BY c."Country" ORDER BY total {order}, c."Country" LIMIT 1')
        metric_kind = top_country.get("metric", "revenue")
        if metric_kind == "customer_count":
            sql = ('SELECT c."Country" AS country, COUNT(*) AS total FROM "Customer" c '
                   f'GROUP BY c."Country" ORDER BY total {order}, c."Country" LIMIT 1')
            template = ('按客户数量计算，表现最差的国家是 {value}。' if top_country.get("order") == "asc"
                        else '按客户数量计算，表现最好的国家是 {value}。')
            intent = "top_country_customer_count"
        elif metric_kind == "invoice_count":
            sql = ('SELECT c."Country" AS country, COUNT(*) AS total FROM "Customer" c '
                   'JOIN "Invoice" i ON c."CustomerId" = i."CustomerId" '
                   f'GROUP BY c."Country" ORDER BY total {order}, c."Country" LIMIT 1')
            template = ('订单最少的国家是 {value}。' if top_country.get("order") == "asc"
                        else '订单最多的国家是 {value}。')
            intent = "top_country_invoice_count"
        else:
            if top_country.get("order") == "asc":
                template = ('按销售额计算，表现最差的国家是 {value}。' if top_country.get("assumed")
                            else '销售额最低的国家是 {value}。')
            else:
                template = ('按销售额计算，表现最好的国家是 {value}。' if top_country.get("assumed")
                            else '销售额最高的国家是 {value}。')
            intent = "top_country_sales"
        return SqlPlan(sql, {}, intent, template,
                       semantic_slots={"dimension": "Customer.Country", "metric": "revenue",
                                       "operation": "ranking"})
    # 「有多少张专辑」「员工一共有几个人」这类基础计数
    entity_count = parse_entity_count(question)
    if entity_count:
        table = entity_count["table"]
        # 量词与实体名可能重复首字（「首」+「首歌」→ "首首歌"），这里去重。
        unit, label = entity_count["unit"], entity_count["label"]
        noun = label if label.startswith(unit) else unit + label
        return SqlPlan(f'SELECT COUNT(*) AS value FROM "{table}"', {},
                       f"entity_count_{table.lower()}",
                       f'当前共 {{value}} {noun}。',
                       semantic_slots={"counted_table": table, "operation": "count"})
    # 指名了具体音乐类型的指标（「拉丁音乐类型销量是多少」）→ 直接按类型过滤。
    # 放在排名计划之前，避免落入"未指定类型"的排名/澄清路径。
    genre_metric = parse_genre_metric(question)
    if genre_metric:
        genre_joins = (' FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                       'JOIN "Genre" g ON t."GenreId" = g."GenreId"')
        # 「2024年拉丁音乐类型销量」「巴西的摇滚音乐销量」：把年份/国家也带进 SQL，
        # 否则语义校验会判定"筛选没进参数"（这也是同一根因）。
        genre_filters = ['g."Name" = :genre']
        genre_params = {"genre": genre_metric["genre"]}
        genre_metric_kind = genre_metric["metric"]
        genre_year = re.search(r"((?:18|19|20|21)\d{2})\s*年", question)
        genre_country = next((value for cn, value in COUNTRIES.items() if cn in question), None)
        # 需要 Invoice 表的两种情况：按年份过滤，或统计"买过的客户数"（要 i.CustomerId）。
        # 以前 customer_count 分支自己硬编码了 FROM/JOIN，导致加了国家筛选后
        # SQL 里引用 c."Country" 却没有 JOIN Customer → no such column（500）。
        if genre_year or genre_metric_kind == "customer_count":
            genre_joins += ' JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId"'
        if genre_year:
            genre_filters.append('strftime("%Y", i."InvoiceDate") = :year')
            genre_params["year"] = genre_year.group(1)
        if genre_country:
            if 'JOIN "Invoice" i' not in genre_joins:
                genre_joins += ' JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId"'
            genre_joins += ' JOIN "Customer" c ON i."CustomerId" = c."CustomerId"'
            genre_filters.append('c."Country" = :country')
            genre_params["country"] = genre_country
        genre_where = ' WHERE ' + ' AND '.join(genre_filters)
        label = genre_metric["genre_label"]
        if genre_metric_kind == "customer_count":
            sql = 'SELECT COUNT(DISTINCT i."CustomerId") AS value' + genre_joins + genre_where
            intent = "genre_customer_count_value"
            template = f"买过{label}音乐的客户有 {{value}} 位。"
        elif genre_metric_kind == "revenue":
            sql = ('SELECT ROUND(SUM(il."UnitPrice" * il."Quantity"), 2) AS value'
                   + genre_joins + genre_where)
            intent = "genre_revenue_value"
            template = f"{label}音乐的销售额为 {{value}}。"
        else:
            sql = ('SELECT ROUND(SUM(il."Quantity"), 0) AS value'
                   + genre_joins + genre_where)
            intent = "genre_quantity_value"
            template = f"{label}音乐的销量为 {{value}} 首。"
        return SqlPlan(sql, genre_params, intent, template,
                       semantic_slots={"entity": "genre", "dimension": "Genre.Name",
                                       "metric": genre_metric_kind,
                                       "operation": "aggregate"})
    if music_analysis:
        joins = (' FROM "InvoiceLine" il JOIN "Invoice" i ON il."InvoiceId" = i."InvoiceId" '
                 'JOIN "Customer" c ON i."CustomerId" = c."CustomerId" '
                 'JOIN "Track" t ON il."TrackId" = t."TrackId" '
                 'JOIN "Genre" g ON t."GenreId" = g."GenreId"')
        where = ' WHERE c."Country" = :country' if music_analysis["country"] else ''
        params = {"country": music_analysis["country"]} if music_analysis["country"] else {}
        metric = music_analysis["metric"]
        if metric == "quantity":
            expression, alias = 'SUM(il."Quantity")', "quantity"
        elif metric == "revenue":
            expression, alias = 'ROUND(SUM(il."UnitPrice" * il."Quantity"), 2)', "revenue"
        else:
            expression, alias = 'COUNT(DISTINCT c."CustomerId")', "customer_count"
        sql = (f'SELECT g."Name" AS genre, {expression} AS {alias}' + joins + where +
               f' GROUP BY g."GenreId", g."Name" ORDER BY {alias} DESC, g."GenreId"')
        if not music_analysis["include_ties"]:
            sql += f' LIMIT {music_analysis["limit"]}'
        return SqlPlan(sql, params, f"genre_{metric}_ranking", "音乐类型排名：{rows}", semantic_slots=music_analysis)
    if "音乐类型" in question and ("销量" in question or "最受欢迎" in question or "卖得" in question or "最畅销" in question):
        return SqlPlan('SELECT g."Name" AS genre, SUM(il."Quantity") AS quantity FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" JOIN "Genre" g ON t."GenreId" = g."GenreId" GROUP BY g."GenreId", g."Name" ORDER BY quantity DESC LIMIT 1', {}, "top_genre", "销量最高的音乐类型是 {value}。")
    if "音乐类型" in question and ("销售额排名" in question or "收入排名" in question):
        return SqlPlan('SELECT g."Name" AS genre, ROUND(SUM(il."UnitPrice" * il."Quantity"), 2) AS revenue FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" JOIN "Genre" g ON t."GenreId" = g."GenreId" GROUP BY g."GenreId", g."Name" ORDER BY revenue DESC, g."GenreId"', {}, "genre_revenue", "各音乐类型销售额排名：{rows}")
    if "艺术家" in question and any(w in question for w in ("销量最高", "最受欢迎", "卖得最好", "卖得最多", "销量最好")):
        return SqlPlan('SELECT ar."Name" AS artist, SUM(il."Quantity") AS quantity FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" JOIN "Album" al ON t."AlbumId" = al."AlbumId" JOIN "Artist" ar ON al."ArtistId" = ar."ArtistId" GROUP BY ar."ArtistId", ar."Name" ORDER BY quantity DESC, ar."ArtistId" LIMIT 1', {}, "top_artist", "销量最高的艺术家是 {value}。")
    if "专辑" in question and ("销量最高" in question or "最受欢迎" in question):
        return SqlPlan('SELECT al."Title" AS album, ar."Name" AS artist, SUM(il."Quantity") AS quantity FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" JOIN "Album" al ON t."AlbumId" = al."AlbumId" JOIN "Artist" ar ON al."ArtistId" = ar."ArtistId" GROUP BY al."AlbumId", al."Title", ar."Name" ORDER BY quantity DESC, al."AlbumId" LIMIT 1', {}, "top_album", "销量最高的专辑是 {value}。")
    if "国家" in question and ("销售" in question or "收入" in question):
        # 「2024年各国家销售额」：年份必须进参数，否则语义校验会拒绝（同一根因）。
        country_year = re.search(r"((?:18|19|20|21)\d{2})\s*年", question)
        country_where = ''
        country_params = {}
        if country_year:
            country_where = ' WHERE strftime("%Y", i."InvoiceDate") = :year'
            country_params["year"] = country_year.group(1)
        return SqlPlan('SELECT c."Country" AS country, ROUND(SUM(i."Total"), 2) AS total '
                       'FROM "Customer" c JOIN "Invoice" i ON c."CustomerId" = i."CustomerId"'
                       + country_where +
                       ' GROUP BY c."Country" ORDER BY total DESC',
                       country_params, "country_sales", "各国家销售额排名：{rows}")
    # 「各专辑销量排名」「各艺术家销量排名」
    if "专辑" in question and ("排名" in question or "各专辑" in question):
        return SqlPlan('SELECT al."Title" AS album, SUM(il."Quantity") AS quantity '
                       'FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                       'JOIN "Album" al ON t."AlbumId" = al."AlbumId" '
                       'GROUP BY al."AlbumId", al."Title" ORDER BY quantity DESC, al."AlbumId"',
                       {}, "album_quantity_series", "各专辑销量排名：{rows}",
                       semantic_slots={"dimension": "Album.Title", "metric": "sales_volume"})
    if "艺术家" in question and ("排名" in question or "各艺术家" in question):
        return SqlPlan('SELECT ar."Name" AS artist, SUM(il."Quantity") AS quantity '
                       'FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                       'JOIN "Album" al ON t."AlbumId" = al."AlbumId" '
                       'JOIN "Artist" ar ON al."ArtistId" = ar."ArtistId" '
                       'GROUP BY ar."ArtistId", ar."Name" ORDER BY quantity DESC, ar."ArtistId"',
                       {}, "artist_quantity_series", "各艺术家销量排名：{rows}",
                       semantic_slots={"dimension": "Artist.Name", "metric": "sales_volume"})
    # 「哪个艺术家销量最高」等与既有 top_artist 同义的问法
    if "艺术家" in question and ("哪个" in question or "哪位" in question or "谁" in question) and "销量" in question:
        return SqlPlan('SELECT ar."Name" AS artist, SUM(il."Quantity") AS quantity '
                       'FROM "InvoiceLine" il JOIN "Track" t ON il."TrackId" = t."TrackId" '
                       'JOIN "Album" al ON t."AlbumId" = al."AlbumId" '
                       'JOIN "Artist" ar ON al."ArtistId" = ar."ArtistId" '
                       'GROUP BY ar."ArtistId", ar."Name" ORDER BY quantity DESC, ar."ArtistId" LIMIT 1',
                       {}, "top_artist", "销量最高的艺术家是 {value}。")
    region = next((x for x in REGIONS if x in question), None)
    year = 2024 if "2024" in question else None
    where, params = [], {}
    if region:
        where.append("region = :region"); params["region"] = region
    if year:
        where.append("strftime('%Y', order_date) = :year"); params["year"] = str(year)
    # PostgreSQL uses EXTRACT; compatibility rewriting is handled at execution for V0.1.
    filter_sql = (" WHERE " + " AND ".join(where)) if where else ""
    if "排名" in question or "各区域" in question:
        return SqlPlan("SELECT region, ROUND(SUM(amount - refunded), 2) AS net_sales FROM sales_records" + filter_sql + " GROUP BY region ORDER BY net_sales DESC", params, "regional_ranking", "各区域净销售额排名：{rows}")
    if "退款" in question:
        return SqlPlan("SELECT ROUND(SUM(refunded), 2) AS value FROM sales_records" + filter_sql, params, "refund_total", "退款金额为 {value} 元。")
    scope = (region or "全部区域") + (" 2024 年" if year else "")
    return SqlPlan("SELECT ROUND(SUM(amount - refunded), 2) AS value FROM sales_records" + filter_sql, params, "net_sales", f"{scope}净销售额为 {{value}} 元。")

def execute(session, sql_plan: SqlPlan):
    sql, sql_plan.execution_info = prepare_sql(sql_plan.sql, session.bind.dialect.name)
    sql_plan.execution_info["attempts"] = 1
    try:
        result = session.execute(text(sql), sql_plan.params)
    except SQLAlchemyError as exc:
        repair = repair_after_execution_error(sql, session.bind.dialect.name, exc)
        if not repair:
            raise
        repaired_sql, repair_name = repair
        validate_readonly_sql(repaired_sql)
        result = session.execute(text(repaired_sql), sql_plan.params)
        sql = repaired_sql
        sql_plan.execution_info.update({
            "status": "recovered",
            "repaired": True,
            "attempts": 2,
            "repairs": [*sql_plan.execution_info["repairs"], repair_name],
            "first_error": type(exc).__name__,
        })
    sql_plan.sql = sql
    rows = [dict(row) for row in result.mappings()]
    if sql_plan.intent in ("regional_ranking", "country_sales", "genre_revenue") or sql_plan.intent.startswith("genre_") and sql_plan.intent.endswith("_ranking"):
        if sql_plan.intent == "regional_ranking":
            rendered = "；".join(f"{r['region']} {r['net_sales']:.0f} 元" for r in rows)
        elif sql_plan.intent == "country_sales":
            rendered = "；".join(f"{r['country']} {r['total']:.2f}" for r in rows)
        elif sql_plan.intent == "genre_revenue":
            rendered = "；".join(f"{r['genre']} {r['revenue']:.2f}" for r in rows)
        else:
            key = next(key for key in ("quantity", "revenue", "customer_count") if key in rows[0]) if rows else "quantity"
            visible = rows
            if sql_plan.semantic_slots.get("include_ties") and rows:
                visible = [row for row in rows if row[key] == rows[0][key]]
            rendered = "；".join(f"{r['genre']} {r[key]:.2f}" if isinstance(r[key], float) else f"{r['genre']} {r[key]}" for r in visible)
            rows = visible
        return sql_plan.answer_template.format(rows=rendered), rows
    if sql_plan.intent.endswith("_series"):
        if not rows:
            return "没有符合条件的记录。", rows
        rendered = "；".join(" ".join(str(value) for value in row.values()) for row in rows[:24])
        return sql_plan.answer_template.format(rows=rendered, count=len(rows), value=rendered), rows
    if sql_plan.intent == "best_year_revenue":
        if not rows:
            return "没有销售记录。", rows
        return sql_plan.answer_template.format(
            value=f"{rows[0]['year']} 年（{rows[0]['revenue']:.2f}）"), rows
    if sql_plan.intent == "growth_rate":
        values = {str(row["year"]): float(row["value"]) for row in rows}
        base = values.get(str(sql_plan.params.get("base_year")))
        current = values.get(str(sql_plan.params.get("current_year")))
        if base is None or current is None:
            return "基期或本期没有可比较的数据，无法计算增长率。", rows
        if base == 0:
            return "基期数值为 0，增长率没有定义。", rows
        return sql_plan.answer_template.format(value=f"{(current - base) / base * 100:.2f}"), rows
    if sql_plan.intent.endswith("_flow"):
        if not rows:
            return "没有符合条件的流向记录。", rows
        source_column = "country" if sql_plan.semantic_slots.get("source") == "country" else "year"
        sources = len({row[source_column] for row in rows})
        genres = len({row["genre"] for row in rows})
        rendered = f"共 {len(rows)} 条流向，覆盖 {sources} 个{'国家' if source_column == 'country' else '年份'}、{genres} 个音乐类型"
        return sql_plan.answer_template.format(count=rendered, rows=rendered, value=rendered), rows
    if sql_plan.intent in ("top_country_sales", "top_country_customer_count",
                           "top_country_invoice_count"):
        if not rows:
            return "没有找到符合条件的数据。", rows
        country = rows[0].get('country')
        total = rows[0].get('total')
        # 客户/订单是计数，销售额是金额：分别格式化，避免出现 "412.00" 这种。
        if sql_plan.intent == "top_country_sales":
            detail = f"{country}（{float(total):.2f}）" if total is not None else str(country)
        else:
            detail = f"{country}（{int(total)}）" if total is not None else str(country)
        return sql_plan.answer_template.format(value=detail), rows
    if sql_plan.intent.startswith("entity_count_"):
        if not rows:
            return "没有找到符合条件的数据。", rows
        value = rows[0].get('value')
        return sql_plan.answer_template.format(
            value=int(value) if isinstance(value, (int, float)) else value), rows
    if sql_plan.intent == "top_customer":
        if not rows:
            return "没有符合条件的消费记录。", rows
        return sql_plan.answer_template.format(value=f"{rows[0]['customer']}（{rows[0]['total']:.2f}）"), rows
    if sql_plan.intent == "top_genre":
        if not rows:
            return "没有符合条件的曲目销售记录。", rows
        return sql_plan.answer_template.format(value=f"{rows[0]['genre']}（{rows[0]['quantity']} 首）"), rows
    if sql_plan.intent == "top_artist":
        return sql_plan.answer_template.format(value=f"{rows[0]['artist']}（{rows[0]['quantity']} 首）"), rows
    if sql_plan.intent == "top_album":
        return sql_plan.answer_template.format(value=f"{rows[0]['album']}／{rows[0]['artist']}（{rows[0]['quantity']} 首）"), rows
    if sql_plan.intent in ("customer_count", "country_customer_count", "invoice_count"):
        return sql_plan.answer_template.format(value=str(rows[0]['value'])), rows
    raw_value = rows[0].get('value') if rows else None
    if raw_value is None:
        # 筛选后没有任何匹配记录：明确说明，绝不显示成 0 或编造数值。
        return "没有找到同时满足全部筛选条件的数据。", rows
    return sql_plan.answer_template.format(value=f"{raw_value:.2f}"), rows


def plan(question: str) -> SqlPlan:
    """在规则计划上统一挂载显式条件，确保语义校验能逐条核对绑定。"""
    result = _plan_core(question)
    result.semantic_slots.setdefault("explicit_constraints", extract_constraints(question))
    return result
