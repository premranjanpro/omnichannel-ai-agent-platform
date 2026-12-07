from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_business_api_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "business-api"}


def test_school_cab_hospital_endpoints() -> None:
    fee_res = client.get("/api/school/fees/class-2")
    assert fee_res.status_code == 200
    assert fee_res.json()["admission_fee"] == 15500

    cab_res = client.post(
        "/api/cab/estimate",
        json={"pickup": "Airport", "drop": "City Center", "distance_km": 10, "vehicle_type": "sedan"},
    )
    assert cab_res.status_code == 200
    assert cab_res.json()["estimated_fare_inr"] == 200.0

    doc_res = client.get("/api/hospital/doctors")
    assert doc_res.status_code == 200
    assert len(doc_res.json()["doctors"]) >= 6

    cab_admin = client.get("/api/cab/admin/overview")
    assert cab_admin.status_code == 200
    assert cab_admin.json()["total_bookings"] >= 4

    hosp_admin = client.get("/api/hospital/admin/overview")
    assert hosp_admin.status_code == 200
    assert hosp_admin.json()["total_beds"] >= 50

    # 10-digit phone lookup matches +91 seeded records cleanly
    apts = client.get("/api/hospital/appointments?phone=9820000001")
    assert apts.status_code == 200
    assert apts.json()["count"] >= 1
    labs = client.get("/api/hospital/patients/9820000001/lab-reports")
    assert labs.status_code == 200
    assert labs.json()["count"] >= 1
    cabs = client.get("/api/cab/bookings?phone=9810000001")
    assert cabs.status_code == 200
    assert cabs.json()["count"] >= 1
