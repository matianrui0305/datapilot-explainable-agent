from app.ingest import DocumentImportError, extract
from app.rag import search


def test_json_and_html_import_extract_visible_searchable_text():
    json_document = extract("faq.json", '{"问题":"网络异常", "答案":"检查网关配置"}'.encode())
    html_document = extract("policy.html", b"<style>hidden</style><h1>Warranty</h1><p>Two years</p>")
    assert "网关配置" in json_document["pages"][0]["text"]
    assert "Warranty" in html_document["pages"][0]["text"]
    assert "hidden" not in html_document["pages"][0]["text"]


def test_invalid_json_is_rejected_with_a_clear_error():
    try:
        extract("broken.json", b"{not-json}")
        assert False, "invalid JSON should fail"
    except DocumentImportError as exc:
        assert "JSON" in str(exc)


def test_local_csv_json_and_html_examples_are_retrievable():
    assert search("工业数据网关的标准保修期", limit=1)[0]["document"] == "product_catalog.csv"
    assert search("设备温度异常如何处理", limit=1)[0]["document"] == "maintenance_faq.json"
    assert search("人为损坏是否在保修范围", limit=1)[0]["document"] == "service_policy.html"
