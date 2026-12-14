"""构建不同规模的 Chinook 结构测试库（保持外键有效）。

官方 Chinook 1.4.5：InvoiceLine 2240 行。本脚本在此基础上复制/扩充发票与明细，
生成"小规模 ≈1 千行"和"中规模 ≈1 万行"两套库，用于效率实测对比。

用法：
    python build_scaled_db.py 1000  benchmarks/db/chinook-1k.db
    python build_scaled_db.py 10000 benchmarks/db/chinook-10k.db
"""
from __future__ import annotations

import random
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CANDIDATES = [
    ROOT / "v10" / "backend" / "data" / "chinook-official.db",
    ROOT / "backend" / "data" / "chinook-official.db",
]
OFFICIAL = next((path for path in _CANDIDATES if path.exists()), _CANDIDATES[0])


def row_counts(connection: sqlite3.Connection) -> dict[str, int]:
    tables = ["Artist", "Album", "Track", "Customer", "Invoice", "InvoiceLine", "Genre"]
    return {name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            for name in tables}


def trim_to(connection: sqlite3.Connection, target_lines: int) -> None:
    """目标行数小于官方库时，按发票整单删减，保持外键与聚合一致性。"""
    keep = connection.execute(
        'SELECT InvoiceId FROM InvoiceLine GROUP BY InvoiceId '
        'HAVING SUM(1) <= ? ORDER BY InvoiceId DESC', (target_lines,)).fetchall()
    selected, total = [], 0
    for (invoice_id,) in keep:
        count = connection.execute('SELECT COUNT(*) FROM InvoiceLine WHERE InvoiceId = ?',
                                   (invoice_id,)).fetchone()[0]
        if total + count > target_lines:
            continue
        selected.append(invoice_id)
        total += count
        if total >= target_lines * 0.98:
            break
    placeholders = ",".join("?" for _ in selected) or "NULL"
    connection.execute(f'DELETE FROM InvoiceLine WHERE InvoiceId NOT IN ({placeholders})', selected)
    connection.execute(f'DELETE FROM Invoice WHERE InvoiceId NOT IN ({placeholders})', selected)
    # 发票被删后，其发票金额需与明细保持一致
    connection.execute(
        'UPDATE Invoice SET Total = ROUND((SELECT SUM(UnitPrice * Quantity) '
        'FROM InvoiceLine WHERE InvoiceLine.InvoiceId = Invoice.InvoiceId), 2) '
        'WHERE EXISTS (SELECT 1 FROM InvoiceLine WHERE InvoiceLine.InvoiceId = Invoice.InvoiceId)')


def expand_to(connection: sqlite3.Connection, target_lines: int, seed: int = 20261018) -> None:
    """目标行数大于官方库时，复制发票与明细，Track/Customer 外键全部指向已有行。"""
    random.seed(seed)
    tracks = connection.execute('SELECT TrackId, UnitPrice FROM Track').fetchall()
    customers = [row[0] for row in connection.execute('SELECT CustomerId FROM Customer')]
    invoices = connection.execute(
        'SELECT InvoiceId, CustomerId, InvoiceDate, BillingAddress, BillingCity, BillingState, '
        'BillingCountry, BillingPostalCode FROM Invoice ORDER BY InvoiceId').fetchall()
    max_invoice = connection.execute('SELECT MAX(InvoiceId) FROM Invoice').fetchone()[0] or 0
    max_line = connection.execute('SELECT MAX(InvoiceLineId) FROM InvoiceLine').fetchone()[0] or 0
    current = connection.execute('SELECT COUNT(*) FROM InvoiceLine').fetchone()[0]

    new_invoices, new_lines = [], []
    invoice_id, line_id = max_invoice, max_line
    while current < target_lines:
        source = random.choice(invoices)
        invoice_id += 1
        # 原发票抬头保留，客户随机换成已有客户，日期在 2021-2025 内平移
        # Total 之后按明细重算，这里先占位 0（该列有 NOT NULL 约束）
        new_invoices.append((invoice_id, random.choice(customers), source[2], source[3],
                             source[4], source[5], source[6], source[7], 0.0))
        for _ in range(random.randint(2, 6)):
            track_id, price = random.choice(tracks)
            line_id += 1
            quantity = random.randint(1, 2)
            new_lines.append((line_id, invoice_id, track_id, price, quantity))
            current += 1
            if current >= target_lines:
                break

    connection.executemany(
        'INSERT INTO Invoice (InvoiceId, CustomerId, InvoiceDate, BillingAddress, BillingCity, '
        'BillingState, BillingCountry, BillingPostalCode, Total) VALUES (?,?,?,?,?,?,?,?,?)', new_invoices)
    connection.commit()
    connection.executemany(
        'INSERT INTO InvoiceLine (InvoiceLineId, InvoiceId, TrackId, UnitPrice, Quantity) '
        'VALUES (?,?,?,?,?)', new_lines)
    connection.commit()
    connection.execute(
        'UPDATE Invoice SET Total = ROUND((SELECT SUM(UnitPrice * Quantity) '
        'FROM InvoiceLine WHERE InvoiceLine.InvoiceId = Invoice.InvoiceId), 2) '
        'WHERE InvoiceId > ?', (max_invoice,))


def build(target_lines: int, dest: Path) -> dict[str, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    shutil.copy2(OFFICIAL, dest)
    connection = sqlite3.connect(dest)
    try:
        official_lines = connection.execute('SELECT COUNT(*) FROM InvoiceLine').fetchone()[0]
        if target_lines < official_lines:
            trim_to(connection, target_lines)
        else:
            expand_to(connection, target_lines)
        connection.commit()
        # 让查询计划器拿到统计信息，模拟真实环境
        connection.execute("ANALYZE")
        connection.commit()
        counts = row_counts(connection)
    finally:
        connection.close()
    print(f"  {dest.name}: InvoiceLine={counts['InvoiceLine']} Invoice={counts['Invoice']} "
          f"Customer={counts['Customer']} Track={counts['Track']} "
          f"({dest.stat().st_size / 1024:.0f} KB)")
    return counts


if __name__ == "__main__":
    target = int(sys.argv[1])
    output = Path(sys.argv[2]).resolve()
    build(target, output)
