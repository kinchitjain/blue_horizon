-- cancel_booking.sql
-- Marks a booking as cancelled, verified by guest email.
-- Returns the row only if the update succeeded (no-op if already cancelled).
--
-- Parameters: :booking_id, :email

UPDATE bookings
SET status = 'cancelled'
WHERE id = :booking_id
  AND guest_email = :email
  AND status != 'cancelled'
RETURNING id, confirmation_code, status;
