from fastapi.testclient import TestClient

from app.main import app


def test_schema_catalog_exposes_fields_relationships_and_metrics():
    with TestClient(app) as client:
        response = client.get("/api/schema")
    assert response.status_code == 200
    body = response.json()
    tables = {table["name"]: table for table in body["tables"]}
    assert len(tables) == 12
    assert any(column["name"] == "Country" for column in tables["Customer"]["columns"])
    assert {relation["from"] for relation in body["relationships"]} >= {
        "Invoice.CustomerId", "InvoiceLine.TrackId", "Album.ArtistId",
    }
    assert any(metric["name"] == "net_sales" for metric in body["metrics"])


def test_catalog_covers_all_upstream_physical_fields():
    import sqlite3
    from app.chinook import DB, init_chinook
    from app.schema_catalog import SCHEMA_CATALOG
    init_chinook()
    official = {table['name']:table for table in SCHEMA_CATALOG['tables'] if table['source'] == 'Chinook'}
    assert len(official) == 11
    with sqlite3.connect(DB) as connection:
        for name, table in official.items():
            physical = {row[1] for row in connection.execute(f'PRAGMA table_info("{name}")')}
            assert physical == {column['name'] for column in table['columns']}, name
