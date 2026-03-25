-- check_booking_conflict.sql
-- Detects overlapping confirmed bookings for a room.
-- Returns a row if a conflict exists, no rows if the room is free.
--
-- Parameters: :room_id, :check_in, :check_out

SELECT id
FROM bookings
WHERE room_id = :room_id
  AND status != 'cancelled'
  AND check_in  < :check_out
  AND check_out > :check_in;
