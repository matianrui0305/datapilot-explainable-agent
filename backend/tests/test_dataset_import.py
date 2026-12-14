import hashlib
import json
import base64
import io
import zipfile
from pathlib import Path

import pytest

from app import dataset_import as datasets
from app.chinook import DB, init_chinook
from app.main import app
from fastapi.testclient import TestClient


@pytest.fixture()
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(datasets, "ROOT", tmp_path)
    monkeypatch.setattr(datasets, "REGISTRY", tmp_path / "registry.json")
    return tmp_path


def test_csv_upload_is_isolated_and_can_enrich_chinook(isolated_registry):
    init_chinook()
    before = hashlib.sha256(DB.read_bytes()).hexdigest()
    content = (
        "Country,Region\nUSA,North America\nCanada,North America\nBrazil,South America\n"
        "France,Europe\nGermany,Europe\nUnited Kingdom,Europe\n"
    ).encode()
    item = datasets.import_dataset("country_region.csv", content)
    assert item["isolation"] == "independent_sqlite_query_only_attach"
    assert Path(datasets.get_dataset(item["id"])["db_path"]).parent == isolated_registry

    result = datasets.query_with_chinook(item["id"], "各区域销售额排名")
    assert result["rows"]
    assert result["sql_validation"]["attached_mode"] == "query_only+authorizer"
    assert {row["region"] for row in result["rows"]} >= {"North America", "Europe"}
    assert hashlib.sha256(DB.read_bytes()).hexdigest() == before


def test_json_upload_and_exact_delete(isolated_registry):
    content = json.dumps([{"国家": "Canada", "大区": "北美"}], ensure_ascii=False).encode()
    item = datasets.import_dataset("映射.json", content)
    path = Path(datasets.get_dataset(item["id"])["db_path"])
    assert path.exists()
    assert datasets.delete_dataset(item["id"]) == {"id": item["id"], "deleted": True}
    assert not path.exists()
    with pytest.raises(datasets.DatasetImportError):
        datasets.get_dataset(item["id"])


def test_invalid_columns_and_unsupported_mapping_are_rejected(isolated_registry):
    with pytest.raises(datasets.DatasetImportError, match="列名"):
        datasets.import_dataset("bad.csv", b"bad-name,value\na,b\n")
    item = datasets.import_dataset("plain.csv", b"name,value\na,1\n")
    with pytest.raises(datasets.DatasetImportError, match="Country"):
        datasets.query_with_chinook(item["id"], "查询")


def test_dataset_http_import_list_and_ask(isolated_registry):
    content = "Country,Region\nCanada,北美\nUSA,北美\n".encode()
    with TestClient(app) as client:
        imported = client.post("/api/datasets/import", json={
            "filename": "map.csv", "content_base64": base64.b64encode(content).decode()
        })
        assert imported.status_code == 200
        dataset_id = imported.json()["id"]
        assert client.get("/api/datasets").json()["datasets"][0]["id"] == dataset_id
        answer = client.post("/api/ask", json={"question": "北美销售额是多少？", "dataset_id": dataset_id})
        assert answer.status_code == 200
        body = answer.json()
        assert body["mode"] == "data"
        assert "北美销售额" in body["answer"]
        assert body["explanation"]["dataset"]["sha256"] == hashlib.sha256(content).hexdigest()
        assert body["explanation"]["evidence_bundle"]["data_evidence"]


def test_minimal_xlsx_first_sheet_import(isolated_registry):
    workbook = '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'
    rels = '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'
    strings = '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>Country</t></si><si><t>Region</t></si><si><t>Canada</t></si><si><t>北美</t></si></sst>'
    sheet = '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row><row><c t="s"><v>2</v></c><c t="s"><v>3</v></c></row></sheetData></worksheet>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/sharedStrings.xml", strings)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    item = datasets.import_dataset("mapping.xlsx", buffer.getvalue())
    assert item["rows"] == 1
    assert [column["name"] for column in item["columns"]] == ["Country", "Region"]
