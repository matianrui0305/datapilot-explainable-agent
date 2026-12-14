-- DataPilot V1.0.2 schema reference
-- Runtime source of truth remains Chinook_Sqlite.sql and app/database.py.

-- Official Chinook relationship path used by the controlled NL2SQL queries:
-- Customer 1---N Invoice 1---N InvoiceLine N---1 Track N---1 Genre
--                                             |
--                                             N
--                                             |
--                                             1
--                                           Album N---1 Artist

CREATE TABLE sales_records (
    id INTEGER PRIMARY KEY,
    region VARCHAR(20) NOT NULL,
    order_date DATE NOT NULL,
    amount NUMERIC(12, 2) NOT NULL,
    refunded NUMERIC(12, 2) NOT NULL DEFAULT 0
);

-- All 11 official Chinook tables are annotated in app/schema_catalog.py.
-- Below is an abridged relationship reference; Chinook_Sqlite.sql has full DDL.
-- Customer(CustomerId PK, FirstName, LastName, Country)
-- Invoice(InvoiceId PK, CustomerId FK, InvoiceDate, Total)
-- InvoiceLine(InvoiceLineId PK, InvoiceId FK, TrackId FK, UnitPrice, Quantity)
-- Track(TrackId PK, Name, AlbumId FK, GenreId FK)
-- Genre(GenreId PK, Name)
-- Album(AlbumId PK, Title, ArtistId FK)
-- Artist(ArtistId PK, Name)
-- Employee(EmployeeId PK, ReportsTo FK -> Employee.EmployeeId)
-- Customer.SupportRepId FK -> Employee.EmployeeId
-- MediaType(MediaTypeId PK, Name); Track.MediaTypeId FK -> MediaType.MediaTypeId
-- Playlist(PlaylistId PK, Name)
-- PlaylistTrack(PlaylistId FK, TrackId FK, composite PK)

CREATE INDEX idx_sales_records_order_date_region
    ON sales_records(order_date, region);
