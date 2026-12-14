"""Conservative supported-question boundary for the rule-based demo.

Full-match patterns prevent silently discarding unsupported filters. This is
an explicit demo grammar, not an LLM intent classifier.
"""
import re
from .intent_patterns import (
    is_top_customer, parse_music_analysis, parse_customer_count, parse_genre_metric,
    parse_monthly_revenue, parse_best_year, parse_total_quantity,
    parse_genre_track_count, parse_avg_tracks_per_invoice,
    parse_customers_per_country, parse_customer_spend_list,
    parse_artist_metric, parse_album_metric,
    parse_entity_count, parse_top_country_sales,
    parse_growth_rate, parse_flow_matrix,
)

MUSIC = (
    r"音乐商店(?:全部历史)?(?:总销售额|总收入)(?:是多少|多少)?",
    r"音乐商店(?:订单数量|有多少(?:张)?订单)",
    r"音乐商店(?:平均订单金额|客单价)(?:是多少|多少)?",
    r"(?:当前)?客户(?:数量是多少|数量|有多少|有多少个)",
    r"消费最高的客户是谁",
    r"销量最高的音乐类型是什么",
    r"(?:哪个|哪种|哪一个)音乐类型(?:卖得最多|卖得最好|卖出最多|销量最高|最受欢迎)",
    r"各音乐类型(?:销售额|收入)(?:排名|占比|比例|分布)?",
    r"(?:销量最高|最受欢迎|卖得最好|卖得最多)的艺术家是谁",
    r"(?:哪个|哪位|谁)艺术家(?:卖得最好|卖得最多|销量最好)",
    r"(?:最贵|最便宜|价格最高|价格最低)的?(?:曲目|歌曲|单曲)(?:多少钱|是多少|是哪个)?",
    r"(?:销量最高|最受欢迎)的专辑是什么",
    r"各国家销售额(?:排名|占比|比例|分布)?",
    r"(?:20\d{2}年)?各国家销售额(?:排名|占比|比例|分布)?",
    r"各专辑销量排名",
    r"各艺术家销量排名",
    r"(?:哪个|哪位|谁)艺术家销量最高",
    r"(?:美国|加拿大|巴西|法国|德国|英国)(?:客户数量(?:是多少|多少)?|有多少(?:个)?客户)",
    r"(?:美国|加拿大|巴西|法国|德国|英国)(?:销售额|收入)(?:是多少|多少)?",
)
SALES = (
    r"(?:(?:华东|华南|华北)区?)?(?:2024年)?(?:总|净)?销售额(?:是多少|多少)?",
    r"(?:2024年)?各区域销售额(?:排名|占比|比例|分布)?",
)

def supported(question: str) -> bool:
    normalized = re.sub(r"[\s？?。！!]", "", question)
    chinook_year_revenue = bool(re.fullmatch(r"20\d{2}年?Chinook音乐商店(?:的)?销售额(?:是多少|多少)?", normalized, re.I))
    return (is_top_customer(normalized) or parse_customer_count(normalized) is not None
            or parse_music_analysis(normalized) is not None
            or parse_genre_metric(normalized) is not None   # 指定音乐类型的指标
            or parse_monthly_revenue(normalized) is not None
            or parse_best_year(normalized) is not None
            or parse_total_quantity(normalized) is not None
            or parse_genre_track_count(normalized) is not None
            or parse_avg_tracks_per_invoice(normalized) is not None
            or parse_customers_per_country(normalized) is not None
            or parse_customer_spend_list(normalized) is not None
            or parse_artist_metric(normalized) is not None
            or parse_album_metric(normalized) is not None
            or parse_entity_count(normalized) is not None
            or parse_top_country_sales(normalized) is not None
            or parse_growth_rate(normalized) is not None
            or parse_flow_matrix(normalized) is not None
            or chinook_year_revenue
            or any(re.fullmatch(pattern, normalized) for pattern in MUSIC + SALES))
