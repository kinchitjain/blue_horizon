-- insert_booking.sql
-- Creates a new confirmed booking and returns its generated ID.
--
-- Parameters: :confirmation_code, :room_id, :guest_name, :guest_email,
--             :guest_phone, :check_in, :check_out, :num_guests,
--             :total_price, :special_requests

INSERT INTO bookings (
    confirmation_code,
    room_id,
    guest_name,
    guest_email,
    guest_phone,
    check_in,
    check_out,
    num_guests,
    total_price,
    status,
    special_requests
)
VALUES (
    :confirmation_code,
    :room_id,
    :guest_name,
    :guest_email,
    :guest_phone,
    :check_in,
    :check_out,
    :num_guests,
    :total_price,
    'confirmed',
    :special_requests
)
RETURNING id;
