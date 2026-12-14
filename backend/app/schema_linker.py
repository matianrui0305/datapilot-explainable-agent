"""Transparent, rule-based schema linking for the V0.3 demo dataset."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SchemaLink:
    term: str
    field: str
    meaning: str


RULES = (
    ("销售额", "sales_records.amount - sales_records.refunded", "净销售额：订单金额减去已确认退款"),
    ("退款", "sales_records.refunded", "已确认退款金额"),
    ("区域", "sales_records.region", "客户所属服务区域"),
    ("华东", "sales_records.region", "区域筛选值：华东"),
    ("华南", "sales_records.region", "区域筛选值：华南"),
    ("华北", "sales_records.region", "区域筛选值：华北"),
    ("2024", "sales_records.order_date", "订单确认日期的年份筛选"),
    ("客户", "Customer.FirstName / Customer.LastName / Invoice.CustomerId", "官方 Chinook 客户姓名与订单归属关系"),
    ("国家", "Customer.Country", "客户所在国家"),
    ("美国", "Customer.Country", "国家筛选值：USA"),
    ("加拿大", "Customer.Country", "国家筛选值：Canada"),
    ("巴西", "Customer.Country", "国家筛选值：Brazil"),
    ("法国", "Customer.Country", "国家筛选值：France"),
    ("德国", "Customer.Country", "国家筛选值：Germany"),
    ("英国", "Customer.Country", "国家筛选值：United Kingdom"),
    ("音乐类型", "Genre.Name / Track.GenreId", "曲目所属音乐类型"),
    ("销量", "InvoiceLine.Quantity", "订单明细中的购买数量"),
    ("订单", "Invoice.InvoiceId / Invoice.Total", "音乐商店订单及订单总额"),
    ("客单价", "AVG(Invoice.Total)", "全部订单金额的平均值"),
    ("艺术家", "Artist.Name / Album.ArtistId", "专辑所属艺术家"),
    ("专辑", "Album.Title / Track.AlbumId", "曲目所属专辑"),
)


def link(question: str) -> list[dict[str, str]]:
    return [
        {"term": term, "field": field, "meaning": meaning}
        for term, field, meaning in RULES
        if term in question
    ]
