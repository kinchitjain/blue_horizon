-- drop.sql
-- Drops all tables in reverse dependency order.
-- Safe for development — replace with Alembic migrations in production.

DROP TABLE IF EXISTS bookings CASCADE;
DROP TABLE IF EXISTS hotel_documents CASCADE;
DROP TABLE IF EXISTS rooms CASCADE;
