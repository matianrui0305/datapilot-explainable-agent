from app.database import init_db
from app.evidence_bundle import build


def test_local_sales_bundle_contains_contributing_records_not_only_aggregate():
    init_db()
    bundle = build("hybrid", "2024年华东净销售额为316000元。", {
        "sql": "SELECT ROUND(SUM(amount - refunded), 2) AS value FROM sales_records WHERE region = :region AND strftime('%Y', order_date) = :year",
        "params": {"region": "华东", "year": "2024"},
        "rows": [{"value": 316000}],
        "data_source": "自建经营销售样例",
        "sources": [{"document": "metric_definition.md", "chunk": 1,
                     "snippet": "净销售额定义为订单金额减去已确认退款金额。"}],
    })
    raw = bundle["data_evidence"]["source_records"]
    assert raw["record_kind"] == "contributing_source_records"
    assert raw["total_matching_records"] >= 1
    assert sum(float(row["net_sales_contribution"]) for row in raw["records"]) == 316000
    assert bundle["document_evidence"][0]["quote"].startswith("净销售额")
    assert bundle["limitations"]


def test_aggregate_result_is_not_mislabeled_as_raw_source_records():
    bundle = build("data", "各国家销售额", {
        "sql": "SELECT Customer.Country, SUM(Invoice.Total) AS total FROM Customer JOIN Invoice ON Customer.CustomerId = Invoice.CustomerId GROUP BY Customer.Country",
        "params": {}, "rows": [{"Country": "USA", "total": 523.06}],
        "data_source": "官方 Chinook 1.4.5", "sources": [],
    })
    assert bundle["data_evidence"]["source_records"] is None
    assert "未将聚合结果冒充原始记录" in bundle["data_evidence"]["record_disclosure"]
    assert bundle["technical_trace"]["sql"].startswith("SELECT")


def test_customer_count_exposes_bounded_customer_source_records():
    bundle = build("data", "当前客户数量为 59。", {
        "intent": "customer_count", "sql": 'SELECT COUNT(*) AS value FROM "Customer"',
        "params": {}, "rows": [{"value": 59}],
        "data_source": "官方 Chinook 1.4.5", "sources": [],
    })
    raw = bundle["data_evidence"]["source_records"]
    assert raw["total_matching_records"] == 59
    assert raw["shown_records"] == 20
    assert raw["truncated"] is True
    assert raw["records"][0]["customer_id"] == 1


def test_top_customer_exposes_winning_customer_invoice_records():
    bundle = build("data", "消费金额最高的客户是 Helena Holý（49.62）。", {
        "intent": "top_customer",
        "sql": "SELECT c.CustomerId AS customer_id FROM Customer c JOIN Invoice i ON c.CustomerId=i.CustomerId",
        "params": {}, "rows": [{"customer_id": 6, "customer": "Helena Holý", "total": 49.62}],
        "data_source": "官方 Chinook 1.4.5", "sources": [],
    })
    raw = bundle["data_evidence"]["source_records"]
    assert raw["records"]
    assert raw["summary"]["total_spend"] == 49.62


def test_formula_bundle_contains_template_substitution_and_source():
    bundle = build("calculation", "净销售额为920元", {
        "formula": {"formula": {"name": "净销售额", "expression": "订单金额 - 已确认退款金额",
                                  "document": "metric_definition.md", "page": 1, "sha256": "abc"},
                    "inputs": {"订单金额": "1000", "已确认退款金额": "80"},
                    "substituted": "1000.00 - 80.00", "result": "920", "unit": "元",
                    "precision": "Decimal, 28 significant digits"},
        "sources": [],
    })
    assert bundle["calculation"]["substituted"] == "1000.00 - 80.00"
    assert bundle["calculation"]["document"] == "metric_definition.md"


def test_structured_answer_exposes_business_contract_original_quotes():
    init_db()
    bundle = build('data', '华东净销售额为316000元', {
        'sql': "SELECT SUM(amount-refunded) FROM sales_records WHERE region=:region",
        'params': {'region': '华东'}, 'rows': [{'value': 316000}],
        'data_source': 'sales_records（自建经营销售样例）',
        'semantic_contracts': [{
            'id': 'metric-net-sales', 'canonical_name': '销售额',
            'document': 'metric_definition.md', 'page': 1, 'sha256': 'a' * 64,
            'original_text': '销售额定义为已确认订单金额减去已确认退款金额。',
            'formula_source': {
                'document': 'metric_definition.md', 'page': 1, 'sha256': 'a' * 64,
                'original_text': '计算公式：净销售额 = 订单金额 - 已确认退款金额。',
            },
        }],
    })
    quotes = [item['quote'] for item in bundle['document_evidence']]
    assert '销售额定义为已确认订单金额减去已确认退款金额。' in quotes
    assert '计算公式：净销售额 = 订单金额 - 已确认退款金额。' in quotes
    assert bundle['data_evidence']['source_records']['records']
