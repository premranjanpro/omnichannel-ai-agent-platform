from biz_core.store import CAB_BOOKINGS, CAB_DRIVERS, DRIVER_PAYOUTS
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/cab", tags=["cab-admin", "cab-driver", "cab-corporate"])


class AssignDriverRequest(BaseModel):
    driver_id: str = Field(min_length=2)


class RegisterDriverRequest(BaseModel):
    name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    vehicle_type: str = Field(default="sedan", pattern=r"^(hatchback|sedan|suv)$")
    vehicle_no: str = Field(min_length=4)


@router.get("/admin/overview", operation_id="get_cab_admin_overview")
def get_cab_admin_overview() -> dict:
    bookings = list(CAB_BOOKINGS.values())
    drivers = list(CAB_DRIVERS.values())
    payouts = list(DRIVER_PAYOUTS.values())
    return {
        "total_bookings": len(bookings),
        "unassigned_bookings": sum(1 for b in bookings if b["status"] == "pending_assign"),
        "confirmed_or_active": sum(1 for b in bookings if b["status"] in {"confirmed", "on_trip"}),
        "completed_bookings": sum(1 for b in bookings if b["status"] == "completed"),
        "available_drivers": sum(1 for d in drivers if d["status"] == "available"),
        "pending_payouts_inr": sum(float(p["amount_inr"]) for p in payouts if p["status"] == "pending"),
        "today_gross_revenue_inr": sum(float(b.get("fare_inr") or 0) for b in bookings if b["status"] != "cancelled"),
    }


@router.get("/admin/unassigned-bookings", operation_id="list_unassigned_cab_bookings")
def list_unassigned_cab_bookings() -> dict:
    rows = [b for b in CAB_BOOKINGS.values() if b["status"] == "pending_assign"]
    return {"count": len(rows), "unassigned_bookings": rows}


@router.post("/admin/bookings/{booking_id}/assign", operation_id="assign_cab_driver")
def assign_cab_driver(booking_id: str, body: AssignDriverRequest) -> dict:
    rec = CAB_BOOKINGS.get(booking_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    drv = CAB_DRIVERS.get(body.driver_id)
    if drv is None:
        raise HTTPException(status_code=404, detail="Driver not found")
    rec["driver_id"] = drv["driver_id"]
    rec["driver_name"] = drv["name"]
    rec["status"] = "confirmed"
    drv["status"] = "on_trip"
    return {"booking_id": booking_id, "driver_id": drv["driver_id"], "driver_name": drv["name"], "status": rec["status"]}


@router.get("/admin/drivers", operation_id="list_cab_drivers")
def list_cab_drivers(status: str | None = None) -> dict:
    rows = list(CAB_DRIVERS.values())
    if status:
        rows = [d for d in rows if d["status"] == status.strip().lower()]
    return {"count": len(rows), "drivers": rows}


@router.post("/admin/drivers", operation_id="register_cab_driver")
def register_cab_driver(body: RegisterDriverRequest) -> dict:
    did = f"DRV-{101 + len(CAB_DRIVERS)}"
    rec = {
        "driver_id": did,
        "name": body.name.strip(),
        "phone": body.phone.strip(),
        "vehicle_type": body.vehicle_type,
        "vehicle_no": body.vehicle_no.strip().upper(),
        "status": "available",
        "rating": 5.0,
        "today_trips": 0,
        "today_earnings_inr": 0,
        "weekly_payout_inr": 0,
        "lat": 28.6139,
        "lng": 77.2090,
    }
    CAB_DRIVERS[did] = rec
    return {"status": "created", "driver": rec}


@router.get("/admin/payouts", operation_id="list_driver_payouts")
def list_driver_payouts(status: str | None = None) -> dict:
    rows = list(DRIVER_PAYOUTS.values())
    if status:
        rows = [p for p in rows if p["status"] == status.strip().lower()]
    return {"count": len(rows), "payouts": rows}


@router.post("/admin/payouts/{payout_id}/settle", operation_id="settle_driver_payout")
def settle_driver_payout(payout_id: str) -> dict:
    p = DRIVER_PAYOUTS.get(payout_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Payout record not found")
    p["status"] = "settled"
    return {"payout_id": payout_id, "status": "settled", "amount_inr": p["amount_inr"]}


@router.get("/driver/earnings", operation_id="get_driver_earnings")
def get_driver_earnings(driver_id: str = "DRV-101") -> dict:
    drv = CAB_DRIVERS.get(driver_id)
    if drv is None:
        return {"driver_id": driver_id, "today_trips": 8, "today_earnings_inr": 2450, "weekly_payout_inr": 14800, "status": "settled"}
    return {
        "driver_id": driver_id,
        "driver_name": drv["name"],
        "today_trips": drv["today_trips"],
        "today_earnings_inr": drv["today_earnings_inr"],
        "weekly_payout_inr": drv["weekly_payout_inr"],
        "status": drv["status"],
    }


@router.get("/corporate/invoice", operation_id="get_corporate_invoice")
def get_corporate_invoice(company_code: str = "ACME") -> dict:
    return {"company_code": company_code, "month": "2026-12", "total_rides": 42, "amount_due_inr": 38500, "gst_invoice": "INV-CORP-902"}
