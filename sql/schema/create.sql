-- create.sql
-- Creates all tables and indexes for Blue Horizon.

CREATE TABLE IF NOT EXISTS rooms (
    id              SERIAL PRIMARY KEY,
    room_number     VARCHAR(10) UNIQUE NOT NULL,
    room_type       VARCHAR(20) NOT NULL CHECK (room_type IN ('standard','deluxe','suite','penthouse')),
    floor           INTEGER NOT NULL,
    capacity        INTEGER NOT NULL DEFAULT 2,
    price_per_night NUMERIC(10,2) NOT NULL,
    amenities       TEXT[] DEFAULT '{}',
    description     TEXT,
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bookings (
    id                  SERIAL PRIMARY KEY,
    confirmation_code   VARCHAR(12) UNIQUE NOT NULL,
    room_id             INTEGER REFERENCES rooms(id),
    guest_name          VARCHAR(100) NOT NULL,
    guest_email         VARCHAR(150) NOT NULL,
    guest_phone         VARCHAR(20),
    check_in            DATE NOT NULL,
    check_out           DATE NOT NULL,
    num_guests          INTEGER DEFAULT 1,
    total_price         NUMERIC(10,2) NOT NULL,
    status              VARCHAR(20) DEFAULT 'confirmed'
                            CHECK (status IN ('pending','confirmed','cancelled','completed')),
    special_requests    TEXT,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT valid_dates CHECK (check_out > check_in)
);

CREATE TABLE IF NOT EXISTS hotel_documents (
    id          SERIAL PRIMARY KEY,
    category    VARCHAR(50) NOT NULL,
    title       VARCHAR(200) NOT NULL,
    content     TEXT NOT NULL,
    source      VARCHAR(100),
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_bookings_room_dates
    ON bookings(room_id, check_in, check_out)
    WHERE status != 'cancelled';

CREATE INDEX IF NOT EXISTS idx_bookings_email ON bookings(guest_email);
CREATE INDEX IF NOT EXISTS idx_rooms_type ON rooms(room_type);
CREATE INDEX IF NOT EXISTS idx_docs_category ON hotel_documents(category);
