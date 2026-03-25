-- get_room_by_id.sql
-- Fetches a single active room for booking validation.
--
-- Parameters: :room_id

SELECT
    r.id,
    r.room_number,
    r.room_type,
    r.price_per_night,
    r.capacity,
    r.is_active
FROM rooms r
WHERE r.id = :room_id
  AND r.is_active = TRUE;
