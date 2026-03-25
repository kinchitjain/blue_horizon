-- get_hotel_snapshot.sql
-- Fetches a complete snapshot of the hotel's current state for Aria's context.
-- Returns one row per active room with live occupancy status for today.

SELECT
    r.id,
    r.room_number,
    r.room_type,
    r.floor,
    r.capacity,
    r.price_per_night,
    r.amenities,
    r.description,
    CASE
        WHEN EXISTS (
            SELECT 1 FROM bookings b
            WHERE b.room_id = r.id
              AND b.status = 'confirmed'
              AND b.check_in <= CURRENT_DATE
              AND b.check_out  > CURRENT_DATE
        ) THEN 'occupied'
        ELSE 'available'
    END AS today_status,
    (
        SELECT COUNT(*) FROM bookings b
        WHERE b.room_id = r.id
          AND b.status = 'confirmed'
          AND b.check_out > CURRENT_DATE
    ) AS upcoming_bookings
FROM rooms r
WHERE r.is_active = TRUE
ORDER BY r.room_type, r.price_per_night;
