-- get_booking_by_code.sql
-- Used by the agentic tool get_booking.
-- Looks up a booking by confirmation code + guest email.
--
-- Parameters: :code, :email

SELECT
    b.*,
    r.room_number,
    r.room_type
FROM bookings b
JOIN rooms r ON r.id = b.room_id
WHERE b.confirmation_code = :code
  AND b.guest_email = :email;
