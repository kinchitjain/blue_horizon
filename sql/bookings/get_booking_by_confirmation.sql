-- get_booking_by_confirmation.sql
-- Retrieves a booking with room details, verified by confirmation code + guest email.
-- Used by the "My Booking" page on the frontend.
--
-- Parameters: :confirmation_code, :email

SELECT
    b.*,
    r.room_number,
    r.room_type
FROM bookings b
JOIN rooms r ON r.id = b.room_id
WHERE UPPER(b.confirmation_code) = UPPER(:confirmation_code)
  AND LOWER(b.guest_email)       = LOWER(:email);
