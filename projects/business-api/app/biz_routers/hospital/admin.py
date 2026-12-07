from biz_core.store import (
    APPOINTMENTS,
    HOSPITAL_BEDS,
    HOSPITAL_BILLS,
    HOSPITAL_PATIENTS,
    INSURANCE_CLAIMS,
)
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/hospital", tags=["hospital-admin", "hospital-doctor"])


class ClaimDecisionRequest(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    notes: str = Field(default="")


@router.get("/doctor/patient-queue", operation_id="get_doctor_queue")
def get_doctor_queue(doctor_id: str = "dr-mehta") -> dict:
    waiting = [a for a in APPOINTMENTS.values() if a.get("doctor_id") == doctor_id and a.get("status") in {"confirmed", "rescheduled"}]
    return {
        "doctor_id": doctor_id,
        "waiting_count": len(waiting),
        "queue": waiting,
        "next_patient": waiting[0]["patient_name"] if waiting else "No patients waiting",
    }


@router.get("/admin/overview", operation_id="get_hospital_admin_overview")
def get_hospital_admin_overview() -> dict:
    total_beds = sum(int(b["total"]) for b in HOSPITAL_BEDS.values())
    avail_beds = sum(int(b["available"]) for b in HOSPITAL_BEDS.values())
    pending_claims = [c for c in INSURANCE_CLAIMS.values() if c["status"] == "pending_review"]
    return {
        "total_patients": len(HOSPITAL_PATIENTS),
        "admitted_patients": sum(1 for p in HOSPITAL_PATIENTS.values() if p.get("admitted")),
        "active_appointments": sum(1 for a in APPOINTMENTS.values() if a["status"] in {"confirmed", "rescheduled"}),
        "total_beds": total_beds,
        "available_beds": avail_beds,
        "pending_insurance_claims": len(pending_claims),
        "pending_claims_amount_inr": sum(float(c["amount_inr"]) for c in pending_claims),
    }


@router.get("/admin/beds", operation_id="list_hospital_beds")
def list_hospital_beds() -> dict:
    return {"wards": list(HOSPITAL_BEDS.values())}


@router.post("/admin/beds/{ward}/allocate", operation_id="allocate_hospital_bed")
def allocate_hospital_bed(ward: str, phone: str = "+919820000001") -> dict:
    matched_key = next((k for k in HOSPITAL_BEDS if k.lower() == ward.strip().lower()), None)
    if matched_key is None:
        raise HTTPException(status_code=404, detail="Ward not found")
    bed = HOSPITAL_BEDS[matched_key]
    if bed["available"] <= 0:
        raise HTTPException(status_code=409, detail=f"No beds available in {matched_key}")
    bed["occupied"] += 1
    bed["available"] -= 1
    pat = HOSPITAL_PATIENTS.get(phone.strip())
    if pat:
        pat["admitted"] = True
        pat["ward"] = matched_key
    return {"ward": matched_key, "remaining_available": bed["available"], "patient_phone": phone}


@router.get("/admin/claims", operation_id="list_insurance_claims")
def list_insurance_claims(status: str | None = None) -> dict:
    rows = list(INSURANCE_CLAIMS.values())
    if status:
        rows = [c for c in rows if c["status"] == status.strip().lower()]
    return {"count": len(rows), "claims": rows}


@router.post("/admin/claims/{claim_id}/decide", operation_id="decide_insurance_claim")
def decide_insurance_claim(claim_id: str, body: ClaimDecisionRequest) -> dict:
    claim = INSURANCE_CLAIMS.get(claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    claim["status"] = "approved" if body.decision == "approve" else "rejected"
    claim["admin_notes"] = body.notes
    return claim


@router.get("/admin/patients", operation_id="list_hospital_patients")
def list_hospital_patients() -> dict:
    rows = list(HOSPITAL_PATIENTS.values())
    return {"count": len(rows), "patients": rows}


@router.get("/admin/revenue-report", operation_id="get_hospital_revenue_report")
def get_hospital_revenue_report() -> dict:
    all_bills = [b for bl in HOSPITAL_BILLS.values() for b in bl]
    paid = sum(float(b["amount_inr"]) for b in all_bills if b["status"] == "paid")
    pending = sum(float(b["amount_inr"]) for b in all_bills if b["status"] != "paid")
    return {
        "total_bills": len(all_bills),
        "collected_inr": paid,
        "pending_insurance_or_due_inr": pending,
    }
