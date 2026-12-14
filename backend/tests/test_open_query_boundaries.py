import pytest
from app.open_nl2sql import _validate_query
from app.sql_guard import UnsafeSqlError


def plan(sql, tables):
    return {"sql": sql, "params": {}, "used_tables": tables, "used_fields": []}


def test_sql_cannot_hide_candidate_table_violation_in_declaration():
    with pytest.raises(UnsafeSqlError, match="候选集合"):
        _validate_query(plan("SELECT COUNT(*) FROM Invoice", ["Customer"]), {"Customer"})


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM Customer, Invoice",
    "SELECT COUNT(*) FROM Customer CROSS JOIN Invoice",
    "SELECT COUNT(*) FROM Customer JOIN Invoice ON Invoice.CustomerId = Customer.CustomerId OR 1=1",
])
def test_cartesian_or_inflated_join_is_rejected(sql):
    with pytest.raises(UnsafeSqlError):
        _validate_query(plan(sql, ["Customer", "Invoice"]), {"Customer", "Invoice"})


def test_spaced_sum_does_not_evade_repeated_invoice_total_check():
    sql = ('SELECT SUM ( "Invoice" . "Total" ) FROM Invoice '
           'JOIN InvoiceLine ON InvoiceLine.InvoiceId = Invoice.InvoiceId')
    with pytest.raises(UnsafeSqlError, match="重复累计"):
        _validate_query(plan(sql, ["Invoice", "InvoiceLine"]), {"Invoice", "InvoiceLine"})


def test_legitimate_foreign_key_join_is_preserved():
    sql = ('SELECT COUNT(*) FROM Customer '
           'JOIN Invoice ON Invoice.CustomerId = Customer.CustomerId')
    _validate_query(plan(sql, ["Customer", "Invoice"]), {"Customer", "Invoice"})
