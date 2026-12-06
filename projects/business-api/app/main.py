from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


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


class AppointmentRequest(BaseModel):
    patient_name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    doctor_id: str = Field(min_length=2)
    slot: str = Field(min_length=3)


SCHOOL_FEES = {
    "nursery": {"class": "Nursery", "admission_fee": 12000, "monthly_tuition": 3500},
    "class-1": {"class": "Class 1", "admission_fee": 15000, "monthly_tuition": 4200},
    "class-2": {"class": "Class 2", "admission_fee": 15500, "monthly_tuition": 4500},
    "class-5": {"class": "Class 5", "admission_fee": 18000, "monthly_tuition": 5200},
}

DOCTORS = [
    {"id": "dr-mehta", "name": "Dr. A. Mehta", "department": "General Medicine", "next_slot": "10:30 AM"},
    {"id": "dr-verma", "name": "Dr. R. Verma", "department": "Pediatrics", "next_slot": "11:15 AM"},
]

RATE_PER_KM = {"hatchback": 12.0, "sedan": 15.0, "suv": 20.0}

CAB_BOOKINGS: dict[str, dict] = {
    "CAB-2026-9001": {
        "booking_id": "CAB-2026-9001",
        "status": "confirmed",
        "passenger_name": "Aarav",
        "vehicle_type": "sedan",
        "pickup": "Airport T3",
        "drop": "Connaught Place",
    }
}
APPOINTMENTS: dict[str, dict] = {
    "APT-2026-4012": {
        "appointment_id": "APT-2026-4012",
        "status": "confirmed",
        "patient_name": "Riya",
        "doctor": "Dr. A. Mehta",
        "slot": "10:30 AM",
    }
}
SHOP_ORDERS: dict[str, dict] = {
    "ORD-8834": {
        "order_id": "ORD-8834",
        "customer_name": "Shopper",
        "item": "Wireless Earbuds",
        "qty": 1,
        "total_inr": 1999,
        "status": "placed",
    }
}


def create_app() -> FastAPI:
    """Independent mock Business API (School, Cab, Hospital) consumed over HTTP."""
    app = FastAPI(
        title="Sample Business API",
        version="0.2.0",
        description="External business system with OpenAPI schema for agent tool integration.",
    )

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "business-api"}

    @app.get("/api/school/courses", tags=["school"], operation_id="list_school_courses")
    def list_school_courses() -> dict:
        return {"courses": list(SCHOOL_FEES.values())}

    @app.get("/api/school/fees/{class_name}", tags=["school"], operation_id="get_school_fee")
    def get_school_fee(class_name: str) -> dict:
        key = class_name.strip().lower().replace(" ", "-")
        if key not in SCHOOL_FEES:
            raise HTTPException(status_code=404, detail=f"Fee data not found for '{class_name}'")
        return SCHOOL_FEES[key]

    @app.post("/api/cab/estimate", tags=["cab"], operation_id="estimate_cab_fare")
    def estimate_cab_fare(body: CabEstimateRequest) -> dict:
        base_fare = 50.0
        per_km = RATE_PER_KM[body.vehicle_type]
        estimated = round(base_fare + body.distance_km * per_km, 2)
        return {
            "pickup": body.pickup,
            "drop": body.drop,
            "vehicle_type": body.vehicle_type,
            "distance_km": body.distance_km,
            "estimated_fare_inr": estimated,
        }

    @app.post("/api/cab/bookings", tags=["cab"], operation_id="create_cab_booking")
    def create_cab_booking(body: CabBookingRequest) -> dict:
        record = {
            "booking_id": "CAB-2026-9001",
            "status": "confirmed",
            "passenger_name": body.passenger_name,
            "vehicle_type": body.vehicle_type,
            "pickup": body.pickup,
            "drop": body.drop,
        }
        CAB_BOOKINGS[record["booking_id"]] = record
        return record

    @app.get("/api/cab/bookings/{booking_id}", tags=["cab"], operation_id="get_cab_booking")
    def get_cab_booking(booking_id: str) -> dict:
        rec = CAB_BOOKINGS.get(booking_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Cab booking not found")
        return rec

    @app.post("/api/cab/bookings/{booking_id}/cancel", tags=["cab"], operation_id="cancel_cab_booking")
    def cancel_cab_booking(booking_id: str) -> dict:
        rec = CAB_BOOKINGS.get(booking_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Cab booking not found")
        rec["status"] = "cancelled"
        return rec

    @app.get("/api/hospital/doctors", tags=["hospital"], operation_id="list_hospital_doctors")
    def list_hospital_doctors() -> dict:
        return {"doctors": DOCTORS}

    @app.post("/api/hospital/appointments", tags=["hospital"], operation_id="book_appointment")
    def book_appointment(body: AppointmentRequest) -> dict:
        doc = next((d for d in DOCTORS if d["id"] == body.doctor_id), None)
        if doc is None:
            raise HTTPException(status_code=404, detail="Doctor not found")
        record = {
            "appointment_id": "APT-2026-4012",
            "status": "confirmed",
            "patient_name": body.patient_name,
            "doctor": doc["name"],
            "slot": body.slot,
        }
        APPOINTMENTS[record["appointment_id"]] = record
        return record

    @app.get("/api/hospital/appointments/{appointment_id}", tags=["hospital"], operation_id="get_appointment")
    def get_appointment(appointment_id: str) -> dict:
        rec = APPOINTMENTS.get(appointment_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Appointment not found")
        return rec

    # --- Role-Scoped Multi-Industry Endpoints (11 Sectors) ---
    @app.get("/api/cab/driver/earnings", tags=["cab-driver"], operation_id="get_driver_earnings")
    def get_driver_earnings(driver_id: str = "DRV-101") -> dict:
        return {"driver_id": driver_id, "today_trips": 8, "today_earnings_inr": 2450, "weekly_payout_inr": 14800, "status": "settled"}

    @app.get("/api/cab/corporate/invoice", tags=["cab-corporate"], operation_id="get_corporate_invoice")
    def get_corporate_invoice(company_code: str = "ACME") -> dict:
        return {"company_code": company_code, "month": "2026-12", "total_rides": 42, "amount_due_inr": 38500, "gst_invoice": "INV-CORP-902"}

    @app.post("/api/hotel/customer/book-room", tags=["hotel-customer"], operation_id="book_hotel_room")
    def book_hotel_room(guest_name: str = "Guest", room_type: str = "Deluxe", nights: int = 2) -> dict:
        rate = 4500 if room_type.lower() == "deluxe" else 8500
        return {"booking_id": "HTL-7721", "guest_name": guest_name, "room_type": room_type, "nights": nights, "total_inr": rate * nights, "status": "confirmed"}

    @app.get("/api/hotel/staff/housekeeping", tags=["hotel-staff"], operation_id="get_housekeeping_tasks")
    def get_housekeeping_tasks() -> dict:
        return {"pending_rooms": ["204", "309", "412"], "priority": "Room 204 VIP check-in at 2 PM"}

    @app.get("/api/hospital/doctor/patient-queue", tags=["hospital-doctor"], operation_id="get_doctor_queue")
    def get_doctor_queue(doctor_id: str = "dr-mehta") -> dict:
        return {"doctor_id": doctor_id, "waiting_count": 4, "next_patient": "Aarav Sharma (Token #12)"}

    @app.get("/api/school/parent/fee-status", tags=["school-parent"], operation_id="get_parent_fee_status")
    def get_parent_fee_status(student_id: str = "STU-201") -> dict:
        return {"student_id": student_id, "term": "Q3-2026", "due_inr": 4500, "due_date": "2026-12-15", "status": "pending"}

    @app.post("/api/shop/customer/place-order", tags=["shop-customer"], operation_id="place_shop_order")
    def place_shop_order(customer_name: str = "Shopper", item: str = "Wireless Earbuds", qty: int = 1) -> dict:
        record = {"order_id": "ORD-8834", "customer_name": customer_name, "item": item, "qty": qty, "total_inr": 1999 * qty, "status": "placed"}
        SHOP_ORDERS[record["order_id"]] = record
        return record

    @app.get("/api/shop/orders/{order_id}", tags=["shop-customer"], operation_id="get_shop_order")
    def get_shop_order(order_id: str) -> dict:
        rec = SHOP_ORDERS.get(order_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Order not found")
        return rec

    @app.post("/api/shop/orders/{order_id}/cancel", tags=["shop-customer"], operation_id="cancel_shop_order")
    def cancel_shop_order(order_id: str) -> dict:
        rec = SHOP_ORDERS.get(order_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Order not found")
        rec["status"] = "cancelled"
        return rec

    @app.get("/api/shop/vendor/payout-status", tags=["shop-vendor"], operation_id="get_vendor_payout")
    def get_vendor_payout(vendor_id: str = "VND-55") -> dict:
        return {"vendor_id": vendor_id, "pending_settlement_inr": 42500, "next_payout_date": "2026-12-08", "commission_pct": 8}

    @app.post("/api/realestate/customer/book-site-visit", tags=["realestate-customer"], operation_id="book_site_visit")
    def book_site_visit(customer_name: str = "Buyer", project: str = "Skyline Heights 3BHK", slot: str = "Tomorrow 11 AM") -> dict:
        return {"booking_id": "VIS-3301", "customer_name": customer_name, "project": project, "slot": slot, "status": "confirmed"}

    @app.get("/api/realestate/broker/register-lead", tags=["realestate-broker"], operation_id="check_broker_commission")
    def check_broker_commission(broker_id: str = "BRK-19") -> dict:
        return {"broker_id": broker_id, "registered_leads": 6, "commission_rate_pct": 2.0, "earned_inr": 184000}

    @app.post("/api/finance/customer/check-eligibility", tags=["finance-customer"], operation_id="check_loan_eligibility")
    def check_loan_eligibility(applicant_name: str = "Applicant", monthly_income_inr: int = 85000, loan_type: str = "Home Loan") -> dict:
        max_loan = monthly_income_inr * 48
        return {"applicant_name": applicant_name, "loan_type": loan_type, "eligible_amount_inr": max_loan, "interest_rate_pct": 8.45, "status": "pre_approved"}

    @app.get("/api/finance/dsa/payout-status", tags=["finance-dsa"], operation_id="get_dsa_payout")
    def get_dsa_payout(dsa_id: str = "DSA-402") -> dict:
        return {"dsa_id": dsa_id, "disbursed_this_month_inr": 12000000, "payout_due_inr": 72000}

    @app.post("/api/salon/customer/book-appointment", tags=["salon-customer"], operation_id="book_salon_slot")
    def book_salon_slot(customer_name: str = "Guest", service: str = "HydraFacial", slot: str = "Today 5 PM") -> dict:
        return {"booking_id": "SLN-5510", "customer_name": customer_name, "service": service, "slot": slot, "amount_inr": 2999, "status": "confirmed"}

    @app.get("/api/salon/stylist/roster", tags=["salon-stylist"], operation_id="get_stylist_roster")
    def get_stylist_roster(stylist_name: str = "Kabir") -> dict:
        return {"stylist": stylist_name, "appointments_today": 5, "next_client": "Meera Nair at 4:00 PM"}

    @app.post("/api/auto/customer/book-service", tags=["auto-customer"], operation_id="book_auto_service")
    def book_auto_service(owner_name: str = "Owner", vehicle_model: str = "EV SUV", service_type: str = "Periodic EV Inspection") -> dict:
        return {"booking_id": "EV-6612", "owner_name": owner_name, "vehicle_model": vehicle_model, "service_type": service_type, "estimate_inr": 1499, "status": "scheduled"}

    @app.get("/api/auto/technician/job-card", tags=["auto-technician"], operation_id="get_job_card")
    def get_job_card(job_id: str = "JC-209") -> dict:
        return {"job_id": job_id, "vehicle": "Nexon EV", "battery_soh_pct": 97, "parts_approval_needed": False}

    @app.post("/api/legal/customer/book-consultation", tags=["legal-customer"], operation_id="book_legal_consult")
    def book_legal_consult(client_name: str = "Founder", matter: str = "Company Incorporation & GST") -> dict:
        return {"booking_id": "LEX-1190", "client_name": client_name, "matter": matter, "fee_inr": 1499, "status": "confirmed"}

    @app.get("/api/legal/associate/filing-checklist", tags=["legal-associate"], operation_id="get_filing_checklist")
    def get_filing_checklist(entity_type: str = "Pvt Ltd") -> dict:
        return {"entity_type": entity_type, "required_docs": ["PAN", "Aadhaar", "COI", "Board Resolution"], "due_days": 5}

    @app.post("/api/food/customer/place-order", tags=["food-customer"], operation_id="place_food_order")
    def place_food_order(customer_name: str = "Diner", item: str = "Royal Thali", qty: int = 2) -> dict:
        return {"order_id": "FD-4490", "customer_name": customer_name, "item": item, "qty": qty, "total_inr": 349 * qty, "eta_minutes": 30, "status": "preparing"}

    @app.get("/api/food/rider/pickup-status", tags=["food-rider"], operation_id="get_rider_pickup")
    def get_rider_pickup(rider_id: str = "RDR-88") -> dict:
        return {"rider_id": rider_id, "ready_orders": ["FD-4490"], "pickup_otp": "4821"}

    @app.post("/api/travel/customer/book-package", tags=["travel-customer"], operation_id="book_travel_package")
    def book_travel_package(
        traveler_name: str = "Traveler",
        destination: str = "Kashmir",
        travelers: int = 2,
        travel_date: str = "Next Weekend",
    ) -> dict:
        per_person = 18500 if "kashmir" in destination.lower() else (12999 if "goa" in destination.lower() else 14500)
        total = per_person * max(1, travelers)
        return {
            "booking_id": "TRV-2026-5081",
            "traveler_name": traveler_name,
            "destination": destination,
            "travelers": travelers,
            "travel_date": travel_date,
            "quotation_inr": total,
            "payment_link": "/pay/trv-5081",
            "status": "quoted_and_reserved",
        }

    @app.get("/api/travel/agent/commission", tags=["travel-agent"], operation_id="get_travel_agent_commission")
    def get_travel_agent_commission(agent_id: str = "TRV-AGT-12") -> dict:
        return {"agent_id": agent_id, "bookings_this_month": 9, "commission_pct": 10, "payout_due_inr": 34200}

    return app


app = create_app()
