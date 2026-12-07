from __future__ import annotations


def phone_digits(value: str | None) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def phone_matches(a: str | None, b: str | None) -> bool:
    da, db = phone_digits(a), phone_digits(b)
    return bool(da and db and da == db)


def lookup_by_phone(mapping: dict[str, list[dict]], phone: str) -> list[dict]:
    clean = phone.strip()
    if clean in mapping:
        return mapping[clean]
    for k, val in mapping.items():
        if phone_matches(k, clean):
            return val
    return []


SCHOOL_FEES: dict[str, dict] = {
    "nursery": {"class": "Nursery", "admission_fee": 12000, "monthly_tuition": 3500},
    "class-1": {"class": "Class 1", "admission_fee": 15000, "monthly_tuition": 4200},
    "class-2": {"class": "Class 2", "admission_fee": 15500, "monthly_tuition": 4500},
    "class-5": {"class": "Class 5", "admission_fee": 18000, "monthly_tuition": 5200},
}

RATE_PER_KM: dict[str, float] = {"hatchback": 12.0, "sedan": 15.0, "suv": 20.0}

CAB_TARIFFS: list[dict] = [
    {"vehicle_type": "hatchback", "base_fare_inr": 50, "per_km_inr": 12, "night_surcharge_inr": 100, "free_cancel_mins": 15},
    {"vehicle_type": "sedan", "base_fare_inr": 50, "per_km_inr": 15, "night_surcharge_inr": 150, "free_cancel_mins": 15},
    {"vehicle_type": "suv", "base_fare_inr": 80, "per_km_inr": 20, "night_surcharge_inr": 200, "free_cancel_mins": 15},
]

CAB_DRIVERS: dict[str, dict] = {
    "DRV-101": {
        "driver_id": "DRV-101",
        "name": "Ramesh Yadav",
        "phone": "+919711000101",
        "vehicle_type": "sedan",
        "vehicle_no": "DL-01-CAB-4421",
        "status": "on_trip",
        "rating": 4.9,
        "today_trips": 8,
        "today_earnings_inr": 2450,
        "weekly_payout_inr": 14800,
        "lat": 28.5562,
        "lng": 77.1000,
    },
    "DRV-102": {
        "driver_id": "DRV-102",
        "name": "Suresh Kumar",
        "phone": "+919711000102",
        "vehicle_type": "suv",
        "vehicle_no": "DL-01-CAB-8890",
        "status": "available",
        "rating": 4.8,
        "today_trips": 5,
        "today_earnings_inr": 3100,
        "weekly_payout_inr": 19200,
        "lat": 28.6139,
        "lng": 77.2090,
    },
    "DRV-103": {
        "driver_id": "DRV-103",
        "name": "Mahesh Verma",
        "phone": "+919711000103",
        "vehicle_type": "hatchback",
        "vehicle_no": "HR-26-CAB-1104",
        "status": "available",
        "rating": 4.7,
        "today_trips": 6,
        "today_earnings_inr": 1750,
        "weekly_payout_inr": 11400,
        "lat": 28.4595,
        "lng": 77.0266,
    },
    "DRV-104": {
        "driver_id": "DRV-104",
        "name": "Arjun Singh",
        "phone": "+919711000104",
        "vehicle_type": "sedan",
        "vehicle_no": "UP-16-CAB-5530",
        "status": "offline",
        "rating": 4.6,
        "today_trips": 2,
        "today_earnings_inr": 890,
        "weekly_payout_inr": 9600,
        "lat": 28.5355,
        "lng": 77.3910,
    },
}

CAB_CUSTOMERS: dict[str, dict] = {
    "+919810000001": {
        "customer_id": "CUS-CAB-101",
        "name": "Aarav Sharma",
        "phone": "+919810000001",
        "email": "aarav@swiftride.test",
        "city": "New Delhi",
        "tier": "gold",
        "total_rides": 14,
    },
    "+919810000002": {
        "customer_id": "CUS-CAB-102",
        "name": "Priya Verma",
        "phone": "+919810000002",
        "email": "priya@swiftride.test",
        "city": "Gurugram",
        "tier": "standard",
        "total_rides": 4,
    },
}

CAB_BOOKINGS: dict[str, dict] = {
    "CAB-2026-9001": {
        "booking_id": "CAB-2026-9001",
        "status": "confirmed",
        "passenger_name": "Aarav Sharma",
        "phone": "+919810000001",
        "vehicle_type": "sedan",
        "pickup": "Airport T3",
        "drop": "Connaught Place",
        "fare_inr": 480.0,
        "driver_id": "DRV-101",
        "driver_name": "Ramesh Yadav",
        "ride_otp": "4812",
        "payment_status": "paid",
    },
    "CAB-2026-9002": {
        "booking_id": "CAB-2026-9002",
        "status": "pending_assign",
        "passenger_name": "Priya Verma",
        "phone": "+919810000002",
        "vehicle_type": "suv",
        "pickup": "CyberHub Gurugram",
        "drop": "Noida Sector 62",
        "fare_inr": 940.0,
        "driver_id": None,
        "driver_name": None,
        "ride_otp": "7390",
        "payment_status": "pending",
    },
    "CAB-2026-9003": {
        "booking_id": "CAB-2026-9003",
        "status": "pending_assign",
        "passenger_name": "Karan Malhotra",
        "phone": "+919810000003",
        "vehicle_type": "sedan",
        "pickup": "India Gate",
        "drop": "Airport T1",
        "fare_inr": 350.0,
        "driver_id": None,
        "driver_name": None,
        "ride_otp": "2218",
        "payment_status": "pending",
    },
    "CAB-2026-9004": {
        "booking_id": "CAB-2026-9004",
        "status": "completed",
        "passenger_name": "Aarav Sharma",
        "phone": "+919810000001",
        "vehicle_type": "hatchback",
        "pickup": "Saket Metro",
        "drop": "Hauz Khas",
        "fare_inr": 190.0,
        "driver_id": "DRV-103",
        "driver_name": "Mahesh Verma",
        "ride_otp": "1140",
        "payment_status": "paid",
        "rating": 5,
    },
}

DRIVER_PAYOUTS: dict[str, dict] = {
    "PAY-DRV-01": {
        "payout_id": "PAY-DRV-01",
        "driver_id": "DRV-101",
        "driver_name": "Ramesh Yadav",
        "amount_inr": 14800.0,
        "period": "2026-12-W1",
        "status": "pending",
    },
    "PAY-DRV-02": {
        "payout_id": "PAY-DRV-02",
        "driver_id": "DRV-102",
        "driver_name": "Suresh Kumar",
        "amount_inr": 19200.0,
        "period": "2026-12-W1",
        "status": "pending",
    },
    "PAY-DRV-03": {
        "payout_id": "PAY-DRV-03",
        "driver_id": "DRV-103",
        "driver_name": "Mahesh Verma",
        "amount_inr": 11400.0,
        "period": "2026-12-W1",
        "status": "settled",
    },
}

DOCTORS: list[dict] = [
    {
        "id": "dr-mehta",
        "name": "Dr. A. Mehta",
        "department": "General Medicine",
        "consultation_fee_inr": 600,
        "next_slot": "10:30 AM",
        "available_slots": ["10:30 AM", "11:30 AM", "04:00 PM"],
    },
    {
        "id": "dr-verma",
        "name": "Dr. R. Verma",
        "department": "Pediatrics",
        "consultation_fee_inr": 700,
        "next_slot": "11:15 AM",
        "available_slots": ["11:15 AM", "02:30 PM", "05:30 PM"],
    },
    {
        "id": "dr-kapoor",
        "name": "Dr. S. Kapoor",
        "department": "Cardiology",
        "consultation_fee_inr": 1200,
        "next_slot": "12:00 PM",
        "available_slots": ["12:00 PM", "03:00 PM"],
    },
    {
        "id": "dr-iyer",
        "name": "Dr. N. Iyer",
        "department": "Orthopedics",
        "consultation_fee_inr": 900,
        "next_slot": "01:00 PM",
        "available_slots": ["01:00 PM", "04:30 PM", "06:00 PM"],
    },
    {
        "id": "dr-khan",
        "name": "Dr. Z. Khan",
        "department": "Dermatology",
        "consultation_fee_inr": 800,
        "next_slot": "03:30 PM",
        "available_slots": ["03:30 PM", "05:00 PM"],
    },
    {
        "id": "dr-joshi",
        "name": "Dr. P. Joshi",
        "department": "ENT",
        "consultation_fee_inr": 650,
        "next_slot": "09:45 AM",
        "available_slots": ["09:45 AM", "12:30 PM"],
    },
]

HOSPITAL_PATIENTS: dict[str, dict] = {
    "+919820000001": {
        "patient_id": "UHID-8801",
        "name": "Rohan Kapoor",
        "phone": "+919820000001",
        "email": "rohan@novacare.test",
        "age": 36,
        "blood_group": "O+",
        "insurance_provider": "Star Health Gold",
        "admitted": False,
    },
    "+919820000002": {
        "patient_id": "UHID-8802",
        "name": "Meera Nair",
        "phone": "+919820000002",
        "email": "meera@novacare.test",
        "age": 29,
        "blood_group": "B+",
        "insurance_provider": "HDFC Ergo Optima",
        "admitted": True,
        "ward": "Semi-Private-204",
    },
}

APPOINTMENTS: dict[str, dict] = {
    "APT-2026-4012": {
        "appointment_id": "APT-2026-4012",
        "status": "confirmed",
        "patient_name": "Rohan Kapoor",
        "phone": "+919820000001",
        "doctor_id": "dr-mehta",
        "doctor": "Dr. A. Mehta",
        "department": "General Medicine",
        "slot": "10:30 AM",
        "token_no": 12,
    },
    "APT-2026-4013": {
        "appointment_id": "APT-2026-4013",
        "status": "confirmed",
        "patient_name": "Meera Nair",
        "phone": "+919820000002",
        "doctor_id": "dr-kapoor",
        "doctor": "Dr. S. Kapoor",
        "department": "Cardiology",
        "slot": "12:00 PM",
        "token_no": 4,
    },
}

LAB_REPORTS: dict[str, list[dict]] = {
    "+919820000001": [
        {
            "report_id": "LAB-501",
            "test_name": "Complete Blood Count (CBC)",
            "status": "ready",
            "summary": "Hemoglobin 14.2 g/dL (Normal), WBC 6,800 (Normal)",
            "date": "2026-12-06",
        },
        {
            "report_id": "LAB-502",
            "test_name": "Lipid Profile",
            "status": "ready",
            "summary": "Total Cholesterol 178 mg/dL (Desirable)",
            "date": "2026-12-06",
        },
    ],
    "+919820000002": [
        {
            "report_id": "LAB-503",
            "test_name": "HbA1c Diabetes Screen",
            "status": "processing",
            "summary": "Expected ready by 6:00 PM today",
            "date": "2026-12-07",
        }
    ],
}

HOSPITAL_BILLS: dict[str, list[dict]] = {
    "+919820000001": [
        {"bill_id": "BILL-H-101", "description": "OPD Consultation + Lab Package", "amount_inr": 2150.0, "status": "paid"}
    ],
    "+919820000002": [
        {"bill_id": "BILL-H-102", "description": "Cardiology Workup & Semi-Private Ward", "amount_inr": 18500.0, "status": "pending_insurance"}
    ],
}

HOSPITAL_BEDS: dict[str, dict] = {
    "General": {"ward": "General", "total": 40, "occupied": 31, "available": 9, "daily_rate_inr": 1800},
    "Semi-Private": {"ward": "Semi-Private", "total": 24, "occupied": 19, "available": 5, "daily_rate_inr": 4200},
    "ICU": {"ward": "ICU", "total": 12, "occupied": 10, "available": 2, "daily_rate_inr": 12500},
}

INSURANCE_CLAIMS: dict[str, dict] = {
    "CLM-2026-301": {
        "claim_id": "CLM-2026-301",
        "patient_name": "Meera Nair",
        "phone": "+919820000002",
        "insurer": "HDFC Ergo Optima",
        "amount_inr": 18500.0,
        "status": "pending_review",
    },
    "CLM-2026-302": {
        "claim_id": "CLM-2026-302",
        "patient_name": "Suresh Gupta",
        "phone": "+919820000009",
        "insurer": "Star Health Gold",
        "amount_inr": 62000.0,
        "status": "pending_review",
    },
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
