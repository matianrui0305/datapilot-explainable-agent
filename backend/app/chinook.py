"""Official Chinook SQLite database, isolated from legacy demo data."""
import hashlib
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

DATA = Path(__file__).resolve().parent.parent / 'data'
DB = DATA / 'chinook-official.db'
LOCK = threading.Lock()
engine = create_engine('sqlite:///' + DB.as_posix(), connect_args={'check_same_thread': False})
ChinookSession = sessionmaker(bind=engine)
MUSIC_INTENTS = {
    'customer_count', 'top_customer', 'top_genre', 'country_sales',
    'store_revenue', 'invoice_count', 'average_invoice', 'top_artist',
    'top_album', 'genre_revenue',
    'country_customer_count', 'country_revenue',
    'genre_quantity_ranking', 'genre_revenue_ranking', 'genre_customer_count_ranking', 'genre_quantity_value', 'genre_revenue_value', 'genre_customer_count_value', 'monthly_revenue_series', 'best_year_revenue', 'total_quantity', 'genre_track_count_series', 'avg_tracks_per_invoice', 'country_customer_count_series', 'customer_spend_series', 'album_quantity_series', 'artist_quantity_series', 'artist_quantity_value', 'artist_revenue_value', 'album_quantity_value', 'album_revenue_value', 'top_country_sales', 'track_price_extreme', 'top_country_customer_count', 'top_country_invoice_count',
    'entity_count_album', 'entity_count_invoice', 'entity_count_track',
    'entity_count_employee', 'entity_count_playlist', 'entity_count_artist',
    'entity_count_genre',
    'growth_rate', 'country_genre_flow', 'year_genre_flow',
}

def init_chinook():
    with LOCK:
        if not DB.exists():
            # Only import into a new staging database: upstream SQL contains DROP.
            staging = DATA / 'chinook-official.staging.db'
            with closing(sqlite3.connect(staging)) as connection:
                connection.executescript((DATA / 'Chinook_Sqlite.sql').read_text(encoding='utf-8-sig'))
                assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
                assert not connection.execute('PRAGMA foreign_key_check').fetchall()
            staging.replace(DB)

def metadata():
    with closing(sqlite3.connect(DB)) as connection:
        counts = {table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in ('Customer','Invoice','InvoiceLine','Track','Album','Artist','Genre')}
        dates = connection.execute('SELECT MIN(InvoiceDate), MAX(InvoiceDate) FROM Invoice').fetchone()
    return {'source': 'Chinook upstream 1.4.5', 'url': 'https://github.com/lerocha/chinook-database', 'sha256': hashlib.sha256((DATA / 'Chinook_Sqlite.sql').read_bytes()).hexdigest(), 'counts': counts, 'invoice_dates': dates}
