-- get_booking_by_id.sql
-- Retrieves a booking with its room details, verified by guest email.
--
-- Parameters: :booking_id, :email

SELECT
    b.*,
    r.room_number,
    r.room_type
FROM bookings b
JOIN rooms r ON r.id = b.room_id
WHERE b.id = :booking_id
  AND b.guest_email = :email;
