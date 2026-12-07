from biz_core.store import (
    CAB_BOOKINGS,
    CAB_CUSTOMERS,
    CAB_DRIVERS,
    CAB_TARIFFS,
    RATE_PER_KM,
    phone_matches,
)
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/cab", tags=["cab", "cab-customer"])


class CabEstimateRequest(BaseModel):
    pickup: str = Field(min_length=2)
    drop: str = Field(min_length=2)
    distance_km: float = Field(gt=0, le=1000)
    vehicle_type: str = Field(default="sedan", pattern=r"^(hatchback|sedan|suv)$")


class CabBookingRequest(BaseModel):
    passenger_name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    pickup: str = Field(min_length=2)
    drop: str = Field(min_length=2)
    vehicle_type: str = Field(default="sedan", pattern=r"^(hatchback|sedan|suv)$")


class RegisterCabCustomerRequest(BaseModel):
    name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    email: str = Field(default="")
    city: str = Field(default="New Delhi")


class RateRideRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="")


@router.get("/tariffs", operation_id="list_cab_tariffs")
def list_cab_tariffs() -> dict:
    return {"tariffs": CAB_TARIFFS}


@router.post("/estimate", operation_id="estimate_cab_fare")
def estimate_cab_fare(body: CabEstimateRequest) -> dict:
    base_fare = 80.0 if body.vehicle_type == "suv" else 50.0
    per_km = RATE_PER_KM[body.vehicle_type]
    estimated = round(base_fare + body.distance_km * per_km, 2)
    return {
        "pickup": body.pickup,
        "drop": body.drop,
        "vehicle_type": body.vehicle_type,
        "distance_km": body.distance_km,
        "estimated_fare_inr": estimated,
    }


@router.post("/customers/register", operation_id="register_cab_customer")
def register_cab_customer(body: RegisterCabCustomerRequest) -> dict:
    phone = body.phone.strip()
    if phone in CAB_CUSTOMERS:
        return {"status": "already_registered", "customer": CAB_CUSTOMERS[phone]}
    rec = {
        "customer_id": f"CUS-CAB-{len(CAB_CUSTOMERS) + 101}",
        "name": body.name.strip(),
        "phone": phone,
        "email": body.email.strip(),
        "city": body.city.strip(),
        "tier": "standard",
        "total_rides": 0,
    }
    CAB_CUSTOMERS[phone] = rec
    return {"status": "registered", "customer": rec}


@router.get("/customers", operation_id="list_cab_customers")
def list_cab_customers(phone: str | None = None) -> dict:
    rows = list(CAB_CUSTOMERS.values())
    if phone:
        rows = [c for c in rows if phone.strip() in c["phone"] or phone_matches(phone, c["phone"])]
    return {"customers": rows}


@router.post("/bookings", operation_id="create_cab_booking")
def create_cab_booking(body: CabBookingRequest) -> dict:
    next_num = 9001 + len(CAB_BOOKINGS)
    bid = f"CAB-2026-{next_num}"
    avail_drv = next(
        (d for d in CAB_DRIVERS.values() if d["status"] == "available" and d["vehicle_type"] == body.vehicle_type),
        next((d for d in CAB_DRIVERS.values() if d["status"] == "available"), None),
    )
    fare = round((80.0 if body.vehicle_type == "suv" else 50.0) + 15.0 * RATE_PER_KM[body.vehicle_type], 2)
    record = {
        "booking_id": bid,
        "status": "confirmed",
        "passenger_name": body.passenger_name,
        "phone": body.phone,
        "vehicle_type": body.vehicle_type,
        "pickup": body.pickup,
        "drop": body.drop,
        "fare_inr": fare,
        "driver_id": avail_drv["driver_id"] if avail_drv else None,
        "driver_name": avail_drv["name"] if avail_drv else None,
        "ride_otp": "5192",
        "payment_status": "pending",
    }
    CAB_BOOKINGS[bid] = record
    return record


@router.get("/bookings", operation_id="list_cab_bookings")
def list_cab_bookings(phone: str | None = None, status: str | None = None) -> dict:
    rows = list(CAB_BOOKINGS.values())
    if phone:
        rows = [b for b in rows if phone.strip() in str(b.get("phone", "")) or phone_matches(phone, str(b.get("phone", "")))]
    if status:
        rows = [b for b in rows if b.get("status") == status.strip().lower()]
    return {"count": len(rows), "bookings": rows}


@router.get("/bookings/{booking_id}", operation_id="get_cab_booking")
def get_cab_booking(booking_id: str) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Cab booking not found")
    return rec


@router.post("/bookings/{booking_id}/cancel", operation_id="cancel_cab_booking")
def cancel_cab_booking(booking_id: str) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Cab booking not found")
    rec["status"] = "cancelled"
    return rec


@router.get("/bookings/{booking_id}/track", operation_id="track_cab_ride")
def track_cab_ride(booking_id: str) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Cab booking not found")
    drv = CAB_DRIVERS.get(str(rec.get("driver_id") or ""))
    return {
        "booking_id": booking_id,
        "status": rec["status"],
        "driver_name": drv["name"] if drv else "Awaiting Assignment",
        "vehicle_no": drv["vehicle_no"] if drv else None,
        "lat": drv["lat"] if drv else None,
        "lng": drv["lng"] if drv else None,
        "eta_minutes": 6 if drv else None,
        "ride_otp": rec.get("ride_otp"),
    }


@router.get("/bookings/{booking_id}/invoice", operation_id="get_cab_invoice")
def get_cab_invoice(booking_id: str) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Cab booking not found")
    fare = float(rec.get("fare_inr") or 300.0)
    gst = round(fare * 0.05, 2)
    return {
        "booking_id": booking_id,
        "invoice_no": f"INV-{booking_id}",
        "passenger_name": rec.get("passenger_name"),
        "base_fare_inr": round(fare - gst, 2),
        "gst_5pct_inr": gst,
        "total_inr": fare,
        "payment_status": rec.get("payment_status", "pending"),
    }


@router.post("/bookings/{booking_id}/rate", operation_id="rate_cab_ride")
def rate_cab_ride(booking_id: str, body: RateRideRequest) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Cab booking not found")
    rec["rating"] = body.rating
    rec["feedback_comment"] = body.comment
    return {"booking_id": booking_id, "rating": body.rating, "status": "rated"}
