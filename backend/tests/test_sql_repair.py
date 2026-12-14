from app.database import SessionLocal, init_db
from app.nl2sql import SqlPlan, execute, prepare_sql, repair_after_execution_error


def test_postgresql_year_function_is_repaired_and_revalidated():
    sql, info = prepare_sql("SELECT * FROM sales_records WHERE strftime('%Y', order_date) = :year", "postgresql")
    assert "EXTRACT(YEAR FROM order_date)" in sql
    assert info == {
        "status": "passed",
        "read_only": True,
        "dialect": "postgresql",
        "repaired": True,
        "repairs": ["SQLite strftime → PostgreSQL EXTRACT"],
    }


def test_sqlite_query_needing_no_repair_is_still_validated():
    sql, info = prepare_sql("SELECT COUNT(*) FROM sales_records", "sqlite")
    assert sql == "SELECT COUNT(*) FROM sales_records"
    assert info["status"] == "passed"
    assert info["repaired"] is False


def test_extract_does_not_hide_an_unauthorized_real_table():
    from app.sql_guard import UnsafeSqlError

    try:
        prepare_sql("SELECT EXTRACT(YEAR FROM order_date) FROM secret_table", "postgresql")
        assert False, "unauthorized table should be rejected"
    except UnsafeSqlError:
        pass


def test_known_execution_error_is_repaired_once_and_traced():
    init_db()
    query = SqlPlan(
        "SELECT ROUND(SUM(amount - refunded), 2) AS value FROM sales_records WHERE DATE_PART('year', order_date) = :year",
        {"year": 2024}, "net_sales", "净销售额为 {value} 元。",
    )
    with SessionLocal() as session:
        answer, rows = execute(session, query)
    assert rows[0]["value"] == 640000
    assert "640000.00" in answer
    assert query.execution_info["status"] == "recovered"
    assert query.execution_info["attempts"] == 2
    assert query.execution_info["repairs"] == ["SQLite DATE_PART → strftime"]
    assert "strftime" in query.sql


def test_unknown_execution_error_has_no_repair():
    assert repair_after_execution_error("SELECT imaginary(value) FROM sales_records", "sqlite", RuntimeError("no such function: imaginary")) is None
