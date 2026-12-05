from fastapi.testclient import TestClient

from app.main import app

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
    assert len(doc_res.json()["doctors"]) == 2
