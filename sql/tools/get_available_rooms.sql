-- get_available_rooms.sql
-- Used by the agentic tool check_room_availability.
-- Identical logic to bookings/get_available_rooms.sql — kept separate
-- so tool queries can evolve independently.
--
-- Parameters: :nights, :room_type, :guests, :check_in, :check_out

SELECT
    r.id              AS room_id,
    r.room_number,
    r.room_type,
    r.price_per_night,
    r.capacity,
    r.amenities,
    r.description,
    r.price_per_night * :nights AS total_price
FROM rooms r
WHERE r.is_active = TRUE
  AND (CAST(:room_type AS VARCHAR) IS NULL OR r.room_type = CAST(:room_type AS VARCHAR))
  AND r.capacity >= :guests
  AND r.id NOT IN (
      SELECT b.room_id FROM bookings b
      WHERE b.status != 'cancelled'
        AND b.check_in  < :check_out
        AND b.check_out > :check_in
  )
ORDER BY r.price_per_night;
