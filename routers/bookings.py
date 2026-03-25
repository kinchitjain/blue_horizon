from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import date
import random
import string
import logging

from database import get_db
from redis_client import cache_get, cache_set, cache_invalidate_pattern, availability_key
from sql_loader import Q
from models import (
    RoomAvailabilityRequest,
    RoomAvailabilityResponse,
    BookingCreateRequest,
    BookingResponse,
    BookingCancelRequest,
    BookingStatus,
)

router = APIRouter(prefix="/bookings", tags=["Bookings"])
logger = logging.getLogger(__name__)


def _generate_confirmation_code() -> str:
    return "BH-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=7))


def _nights(check_in: date, check_out: date) -> int:
    return (check_out - check_in).days


@router.post("/availability", response_model=list[RoomAvailabilityResponse])
async def check_availability(req: RoomAvailabilityRequest, db: AsyncSession = Depends(get_db)):
    """Return all available rooms for the requested date range. Cached 5 min."""
    import asyncio

    if req.check_out <= req.check_in:
        raise HTTPException(status_code=400, detail="check_out must be after check_in.")
    if req.check_in < date.today():
        raise HTTPException(status_code=400, detail="check_in date cannot be in the past.")

    cache_key = availability_key(str(req.check_in), str(req.check_out), req.room_type, req.guests or 1)

    # Cache check with timeout — don't let Redis hang block the DB query
    try:
        cached = await asyncio.wait_for(cache_get(cache_key), timeout=2.0)
        if cached:
            return cached
    except asyncio.TimeoutError:
        logger.warning("Cache check timed out — proceeding to DB query")

    nights = _nights(req.check_in, req.check_out)

    try:
        result = await asyncio.wait_for(
            db.execute(
                Q("bookings/get_available_rooms"),
                {"check_in": req.check_in, "check_out": req.check_out,
                 "room_type": req.room_type, "guests": req.guests or 1, "nights": nights},
            ),
            timeout=10.0,
        )
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="Database query timed out. Please try again.")

    rows = result.mappings().all()
    response = [
        RoomAvailabilityResponse(
            room_id=row["id"], room_number=row["room_number"], room_type=row["room_type"],
            price_per_night=float(row["price_per_night"]), total_price=float(row["total_price"]),
            nights=nights, capacity=row["capacity"],
            amenities=row["amenities"] or [], description=row["description"],
        )
        for row in rows
    ]

    # Cache result in background — don't block the response if Redis is slow
    try:
        await asyncio.wait_for(
            cache_set(cache_key, [r.model_dump() for r in response], ttl=300),
            timeout=2.0,
        )
    except asyncio.TimeoutError:
        logger.warning("Cache set timed out — result not cached")

    return response


@router.post("/", response_model=BookingResponse, status_code=status.HTTP_201_CREATED)
async def create_booking(req: BookingCreateRequest, db: AsyncSession = Depends(get_db)):
    """Reserve a room. Validates availability, persists booking, invalidates cache."""
    if req.check_out <= req.check_in:
        raise HTTPException(status_code=400, detail="check_out must be after check_in.")

    nights = _nights(req.check_in, req.check_out)

    room_result = await db.execute(Q("bookings/get_room_by_id"), {"room_id": req.room_id})
    room = room_result.mappings().first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found or inactive.")
    if room["capacity"] < req.num_guests:
        raise HTTPException(status_code=400,
            detail=f"Room capacity ({room['capacity']}) is less than requested guests ({req.num_guests}).")

    conflict = await db.execute(Q("bookings/check_booking_conflict"),
        {"room_id": req.room_id, "check_in": req.check_in, "check_out": req.check_out})
    if conflict.first():
        raise HTTPException(status_code=409, detail="Room is already booked for these dates.")

    total_price = float(room["price_per_night"]) * nights
    confirmation_code = _generate_confirmation_code()

    insert = await db.execute(Q("bookings/insert_booking"), {
        "confirmation_code": confirmation_code, "room_id": req.room_id,
        "guest_name": req.guest_name, "guest_email": req.guest_email,
        "guest_phone": req.guest_phone, "check_in": req.check_in,
        "check_out": req.check_out, "num_guests": req.num_guests,
        "total_price": total_price, "special_requests": req.special_requests,
    })
    booking_id = insert.scalar_one()
    await db.commit()
    await cache_invalidate_pattern("blue_horizon:availability:*")
    logger.info(f"Booking {confirmation_code} created for room {room['room_number']}")

    return BookingResponse(
        booking_id=booking_id, confirmation_code=confirmation_code,
        room_number=room["room_number"], room_type=room["room_type"],
        guest_name=req.guest_name, guest_email=req.guest_email,
        check_in=req.check_in, check_out=req.check_out, nights=nights,
        total_price=total_price, status=BookingStatus.confirmed,
        special_requests=req.special_requests,
    )


@router.get("/confirm/{confirmation_code}", response_model=BookingResponse)
async def get_booking_by_confirmation(
    confirmation_code: str,
    guest_email: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve a booking by confirmation code + guest email.
    This is the guest-facing lookup — guests know BH-XXXXXXX, not their row ID.
    """
    result = await db.execute(
        Q("bookings/get_booking_by_confirmation"),
        {"confirmation_code": confirmation_code.upper(), "email": guest_email.lower()},
    )
    row = result.mappings().first()
    if not row:
        raise HTTPException(
            status_code=404,
            detail="No booking found. Please check your confirmation code and email address.",
        )
    return BookingResponse(
        booking_id=row["id"], confirmation_code=row["confirmation_code"],
        room_number=row["room_number"], room_type=row["room_type"],
        guest_name=row["guest_name"], guest_email=row["guest_email"],
        check_in=row["check_in"], check_out=row["check_out"],
        nights=_nights(row["check_in"], row["check_out"]),
        total_price=float(row["total_price"]), status=row["status"],
        special_requests=row["special_requests"],
    )


@router.get("/{booking_id}", response_model=BookingResponse)
async def get_booking(booking_id: int, guest_email: str, db: AsyncSession = Depends(get_db)):
    """Retrieve a booking by ID (guest email required for verification)."""
    result = await db.execute(Q("bookings/get_booking_by_id"),
        {"booking_id": booking_id, "email": guest_email})
    row = result.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Booking not found.")
    return BookingResponse(
        booking_id=row["id"], confirmation_code=row["confirmation_code"],
        room_number=row["room_number"], room_type=row["room_type"],
        guest_name=row["guest_name"], guest_email=row["guest_email"],
        check_in=row["check_in"], check_out=row["check_out"],
        nights=_nights(row["check_in"], row["check_out"]),
        total_price=float(row["total_price"]), status=row["status"],
        special_requests=row["special_requests"],
    )


@router.delete("/{booking_id}", status_code=status.HTTP_200_OK)
async def cancel_booking(booking_id: int, req: BookingCancelRequest, db: AsyncSession = Depends(get_db)):
    """Cancel a booking. Verifies ownership via email."""
    result = await db.execute(Q("bookings/cancel_booking"),
        {"booking_id": booking_id, "email": req.guest_email})
    row = result.first()
    if not row:
        raise HTTPException(status_code=404,
            detail="Booking not found, already cancelled, or email mismatch.")
    await db.commit()
    await cache_invalidate_pattern("blue_horizon:availability:*")
    return {"message": "Booking cancelled successfully.", "confirmation_code": row[1]}
