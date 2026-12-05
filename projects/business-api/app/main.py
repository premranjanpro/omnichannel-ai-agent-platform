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
        return {
            "booking_id": "CAB-2026-9001",
            "status": "confirmed",
            "passenger_name": body.passenger_name,
            "vehicle_type": body.vehicle_type,
            "pickup": body.pickup,
            "drop": body.drop,
        }

    @app.get("/api/hospital/doctors", tags=["hospital"], operation_id="list_hospital_doctors")
    def list_hospital_doctors() -> dict:
        return {"doctors": DOCTORS}

    @app.post("/api/hospital/appointments", tags=["hospital"], operation_id="book_appointment")
    def book_appointment(body: AppointmentRequest) -> dict:
        doc = next((d for d in DOCTORS if d["id"] == body.doctor_id), None)
        if doc is None:
            raise HTTPException(status_code=404, detail="Doctor not found")
        return {
            "appointment_id": "APT-2026-4012",
            "status": "confirmed",
            "patient_name": body.patient_name,
            "doctor": doc["name"],
            "slot": body.slot,
        }

    return app


app = create_app()
