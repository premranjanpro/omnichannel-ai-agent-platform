from biz_core.store import (
    APPOINTMENTS,
    DOCTORS,
    HOSPITAL_BILLS,
    HOSPITAL_PATIENTS,
    LAB_REPORTS,
    lookup_by_phone,
    phone_matches,
)
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/hospital", tags=["hospital", "hospital-patient"])


class AppointmentRequest(BaseModel):
    patient_name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    doctor_id: str = Field(min_length=2)
    slot: str = Field(min_length=3)


class RescheduleAppointmentRequest(BaseModel):
    new_slot: str = Field(min_length=3)


class RegisterPatientRequest(BaseModel):
    name: str = Field(min_length=2)
    phone: str = Field(min_length=6)
    email: str = Field(default="")
    age: int = Field(default=30, ge=0, le=120)
    blood_group: str = Field(default="O+")
    insurance_provider: str = Field(default="Self Pay")


@router.get("/doctors", operation_id="list_hospital_doctors")
def list_hospital_doctors(department: str | None = None) -> dict:
    rows = DOCTORS
    if department:
        rows = [d for d in DOCTORS if department.strip().lower() in d["department"].lower()]
    return {"count": len(rows), "doctors": rows}


@router.get("/doctors/{doctor_id}/slots", operation_id="get_doctor_slots")
def get_doctor_slots(doctor_id: str) -> dict:
    doc = next((d for d in DOCTORS if d["id"] == doctor_id), None)
    if doc is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    return {
        "doctor_id": doc["id"],
        "doctor_name": doc["name"],
        "department": doc["department"],
        "consultation_fee_inr": doc["consultation_fee_inr"],
        "available_slots": doc["available_slots"],
    }


@router.post("/patients/register", operation_id="register_hospital_patient")
def register_hospital_patient(body: RegisterPatientRequest) -> dict:
    phone = body.phone.strip()
    if phone in HOSPITAL_PATIENTS:
        return {"status": "already_registered", "patient": HOSPITAL_PATIENTS[phone]}
    uhid = f"UHID-{8801 + len(HOSPITAL_PATIENTS)}"
    rec = {
        "patient_id": uhid,
        "name": body.name.strip(),
        "phone": phone,
        "email": body.email.strip(),
        "age": body.age,
        "blood_group": body.blood_group,
        "insurance_provider": body.insurance_provider,
        "admitted": False,
    }
    HOSPITAL_PATIENTS[phone] = rec
    return {"status": "registered", "patient": rec}


@router.post("/appointments", operation_id="book_appointment")
def book_appointment(body: AppointmentRequest) -> dict:
    doc = next((d for d in DOCTORS if d["id"] == body.doctor_id), None)
    if doc is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    aid = f"APT-2026-{4012 + len(APPOINTMENTS)}"
    record = {
        "appointment_id": aid,
        "status": "confirmed",
        "patient_name": body.patient_name,
        "phone": body.phone,
        "doctor_id": doc["id"],
        "doctor": doc["name"],
        "department": doc["department"],
        "slot": body.slot,
        "token_no": 10 + len(APPOINTMENTS),
    }
    APPOINTMENTS[aid] = record
    return record


@router.get("/appointments", operation_id="list_appointments")
def list_appointments(phone: str | None = None, status: str | None = None) -> dict:
    rows = list(APPOINTMENTS.values())
    if phone:
        rows = [a for a in rows if phone.strip() in str(a.get("phone", "")) or phone_matches(phone, str(a.get("phone", "")))]
    if status:
        rows = [a for a in rows if a.get("status") == status.strip().lower()]
    return {"count": len(rows), "appointments": rows}


@router.get("/appointments/{appointment_id}", operation_id="get_appointment")
def get_appointment(appointment_id: str) -> dict:
    rec = APPOINTMENTS.get(appointment_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return rec


@router.post("/appointments/{appointment_id}/reschedule", operation_id="reschedule_appointment")
def reschedule_appointment(appointment_id: str, body: RescheduleAppointmentRequest) -> dict:
    rec = APPOINTMENTS.get(appointment_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    rec["slot"] = body.new_slot
    rec["status"] = "rescheduled"
    return rec


@router.post("/appointments/{appointment_id}/cancel", operation_id="cancel_appointment")
def cancel_appointment(appointment_id: str) -> dict:
    rec = APPOINTMENTS.get(appointment_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    rec["status"] = "cancelled"
    return rec


@router.get("/patients/{phone}/lab-reports", operation_id="get_patient_lab_reports")
def get_patient_lab_reports(phone: str) -> dict:
    reports = lookup_by_phone(LAB_REPORTS, phone)
    return {"phone": phone.strip(), "count": len(reports), "reports": reports}


@router.get("/patients/{phone}/bills", operation_id="get_patient_bills")
def get_patient_bills(phone: str) -> dict:
    bills = lookup_by_phone(HOSPITAL_BILLS, phone)
    return {"phone": phone.strip(), "count": len(bills), "bills": bills}
