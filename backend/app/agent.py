DOCUMENT_HINTS = ("口径", "定义", "政策", "制度", "如何", "退款", "说明", "解释", "依据", "文档", "论文", "手册", "合同", "报告", "上传")
DATA_HINTS = ("销售额", "金额", "多少", "排名", "区域", "客户", "购买", "销量", "最高", "最喜欢", "音乐")
REGIONS = ("华东", "华南", "华北")
COUNTRIES = ("美国", "加拿大", "巴西", "法国", "德国", "英国")

def route(question: str) -> str:
    """Compatibility wrapper around the auditable evidence router."""
    from .evidence_router import decide
    return decide(question)["mode"]


def needs_clarification(question: str) -> bool:
    """Ask for a scope when an aggregate question has no time or region."""
    # Catalog/customer counts have a defined whole-dataset scope.
    if "音乐商店" in question or any(country in question for country in COUNTRIES):
        return False
    # 「消费最高的客户是谁」「购买金额最大的客户是谁」这类 top-customer 排名
    # 有个明确的"全部历史"口径，不需要再问时间/区域。
    # （原来"金额"这个泛词会把「购买金额最大的客户是谁」误判成缺口径的聚合。）
    from .intent_patterns import is_top_customer
    if is_top_customer(question):
        return False
    is_aggregate = any(word in question for word in ("销售额", "金额", "区域"))
    has_scope = "2024" in question or any(region in question for region in REGIONS)
    is_ranking = "排名" in question or "各区域" in question
    return is_aggregate and not has_scope and not is_ranking
