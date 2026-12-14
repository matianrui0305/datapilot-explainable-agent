import os
from datetime import date
from dotenv import load_dotenv
from sqlalchemy import create_engine, Date, Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./datapilot.db")
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine)

class Base(DeclarativeBase):
    pass

class SalesRecord(Base):
    __tablename__ = "sales_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    region: Mapped[str] = mapped_column(String(20), nullable=False)
    product: Mapped[str] = mapped_column(String(50), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    refunded: Mapped[float] = mapped_column(Float, default=0)


# Chinook-compatible core tables. The names and relationships follow the
# competition-recommended sample database, enabling the NL2SQL layer to grow
# from single-table aggregates to auditable joins.
class Customer(Base):
    __tablename__ = "Customer"
    id: Mapped[int] = mapped_column("CustomerId", Integer, primary_key=True)
    name: Mapped[str] = mapped_column("Name", String(80), nullable=False)
    country: Mapped[str] = mapped_column("Country", String(40), nullable=False)

class Invoice(Base):
    __tablename__ = "Invoice"
    id: Mapped[int] = mapped_column("InvoiceId", Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column("CustomerId", Integer, nullable=False)
    invoice_date: Mapped[date] = mapped_column("InvoiceDate", Date, nullable=False)
    total: Mapped[float] = mapped_column("Total", Float, nullable=False)

class Genre(Base):
    __tablename__ = "Genre"
    id: Mapped[int] = mapped_column("GenreId", Integer, primary_key=True)
    name: Mapped[str] = mapped_column("Name", String(50), nullable=False)

class Track(Base):
    __tablename__ = "Track"
    id: Mapped[int] = mapped_column("TrackId", Integer, primary_key=True)
    name: Mapped[str] = mapped_column("Name", String(120), nullable=False)
    genre_id: Mapped[int] = mapped_column("GenreId", Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column("UnitPrice", Float, nullable=False)

class InvoiceLine(Base):
    __tablename__ = "InvoiceLine"
    id: Mapped[int] = mapped_column("InvoiceLineId", Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column("InvoiceId", Integer, nullable=False)
    track_id: Mapped[int] = mapped_column("TrackId", Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column("UnitPrice", Float, nullable=False)
    quantity: Mapped[int] = mapped_column("Quantity", Integer, nullable=False)

SAMPLE_ROWS = [
    (date(2024, 1, 15), "华东", "智能传感器", 128000, 3000),
    (date(2024, 3, 8), "华东", "工业网关", 86000, 0),
    (date(2024, 4, 20), "华南", "智能传感器", 96000, 2000),
    (date(2024, 6, 12), "华北", "工业网关", 72000, 0),
    (date(2024, 8, 1), "华东", "边缘计算盒", 110000, 5000),
    (date(2024, 9, 18), "华南", "工业网关", 91000, 0),
    (date(2024, 11, 30), "华北", "智能传感器", 68000, 1000),
]

def init_db():
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        if session.query(SalesRecord).count() == 0:
            session.add_all([SalesRecord(order_date=d, region=r, product=p, amount=a, refunded=f) for d, r, p, a, f in SAMPLE_ROWS])
            session.commit()
        if session.query(Customer).count() == 0:
            session.add_all([
                Customer(id=1, name="Luís Gonçalves", country="Brazil"),
                Customer(id=2, name="Leonie Köhler", country="Germany"),
                Customer(id=3, name="François Tremblay", country="Canada"),
                Customer(id=4, name="Roberto Almeida", country="Brazil"),
                Customer(id=5, name="Emma Jones", country="United Kingdom"),
            ])
            session.add_all([Genre(id=1, name="Rock"), Genre(id=2, name="Jazz"), Genre(id=3, name="Classical")])
            session.add_all([
                Track(id=1, name="For Those About To Rock", genre_id=1, unit_price=0.99),
                Track(id=2, name="Blue Rondo", genre_id=2, unit_price=0.99),
                Track(id=3, name="Symphony No. 40", genre_id=3, unit_price=0.99),
                Track(id=4, name="Let There Be Rock", genre_id=1, unit_price=0.99),
            ])
            session.add_all([
                Invoice(id=1, customer_id=1, invoice_date=date(2024, 1, 15), total=3.96),
                Invoice(id=2, customer_id=2, invoice_date=date(2024, 2, 10), total=1.98),
                Invoice(id=3, customer_id=3, invoice_date=date(2024, 3, 6), total=2.97),
                Invoice(id=4, customer_id=1, invoice_date=date(2024, 4, 22), total=1.98),
                Invoice(id=5, customer_id=4, invoice_date=date(2024, 5, 8), total=2.97),
                Invoice(id=6, customer_id=5, invoice_date=date(2024, 6, 3), total=0.99),
            ])
            session.add_all([
                InvoiceLine(id=1, invoice_id=1, track_id=1, unit_price=.99, quantity=2), InvoiceLine(id=2, invoice_id=1, track_id=2, unit_price=.99, quantity=2),
                InvoiceLine(id=3, invoice_id=2, track_id=2, unit_price=.99, quantity=2), InvoiceLine(id=4, invoice_id=3, track_id=3, unit_price=.99, quantity=3),
                InvoiceLine(id=5, invoice_id=4, track_id=4, unit_price=.99, quantity=2), InvoiceLine(id=6, invoice_id=5, track_id=1, unit_price=.99, quantity=3),
                InvoiceLine(id=7, invoice_id=6, track_id=2, unit_price=.99, quantity=1),
            ])
            session.commit()
