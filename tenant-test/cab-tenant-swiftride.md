# Tenant 1: SwiftRide Cabs & Mobility (`swiftride-cabs`)

## 1. URLs
- **Customer / Rider Public Chat**: [http://localhost:5174/chat/swiftride-customer](http://localhost:5174/chat/swiftride-customer)
- **Admin / Fleet Ops Public Chat**: [http://localhost:5174/chat/swiftride-admin-ops](http://localhost:5174/chat/swiftride-admin-ops)
- **Tenant Admin Dashboard**: [http://localhost:5173](http://localhost:5173)
- **Business API Swagger (`/api/cab/*`)**: [http://localhost:8001/docs](http://localhost:8001/docs)

---

## 2. Credentials & Verified Profiles

### Admin UI Logins (`http://localhost:5173`)
| Email | Password | Tenant Role | Name |
| --- | --- | --- | --- |
| `owner@swiftride.in` | `12345678` | `owner` | Vikram Mehta (Owner) |
| `ops.admin@swiftride.in` | `12345678` | `admin` | Neha Kapoor (Ops Admin) |

### Public Chat OTP Profiles (`OTP = 1234`)
| Role | Mobile Number (Enter in OTP box) | Email | Name | Pre-seeded Context |
| --- | --- | --- | --- | --- |
| **Customer 1 (VIP)** | `+919810000001` | `aarav@swiftride.in` | Aarav Sharma | Active ride `CAB-2026-9001` (IGI T3 -> Connaught Place, driver Rajesh Kumar) |
| **Customer 2 (Regular)** | `+919810000002` | `priya@swiftride.in` | Priya Nair | Completed ride `CAB-2026-9002` (Indiranagar -> MG Road) |
| **Admin Chat User** | `+919810000099` | `ops@swiftride.in` | Kabir Verma (Ops Admin) | Unlocks `/api/cab/admin/*`, `/driver/*`, `/corporate/*` + Admin Dispatch KB |

---

## 3. Connected APIs, KBs & Flows

### Customer Agent (`swiftride-customer` — 11 tools)
- `GET /api/cab/tariffs`, `POST /api/cab/estimate`
- `POST /api/cab/customers/register`, `GET /api/cab/customers`
- `POST /api/cab/bookings`, `GET /api/cab/bookings`, `GET /api/cab/bookings/{booking_id}`
- `GET /api/cab/bookings/{booking_id}/track`, `GET /api/cab/bookings/{booking_id}/invoice`
- `POST /api/cab/bookings/{booking_id}/rate`, `POST /api/cab/bookings/{booking_id}/cancel` *(requires confirmation)*
- **KB**: *SwiftRide Rider Policy & Tariff KB* (vehicle tiers, airport surcharge, 3-min free cancel rule, new rider guide, GST invoice).
- **Flows**: *Cab Fare Estimate & Priority Dispatch Branch* + *New Rider Account Registration*.

### Admin Agent (`swiftride-admin-ops` — 9 tools)
- `GET /api/cab/admin/overview`, `GET /api/cab/admin/unassigned-bookings`
- `POST /api/cab/admin/bookings/{booking_id}/assign`
- `GET /api/cab/admin/drivers`, `POST /api/cab/admin/drivers`
- `GET /api/cab/admin/payouts`, `POST /api/cab/admin/payouts/{payout_id}/settle` *(requires confirmation)*
- `GET /api/cab/driver/earnings`, `GET /api/cab/corporate/invoice`
- **KB**: *SwiftRide Fleet Dispatch & Payout SOP*.

### Pre-seeded Sample Data in `business-api`
- **Bookings**: `CAB-2026-9001` (assigned/on_the_way), `CAB-2026-9002` (completed), `CAB-2026-9003` (unassigned SUV at CyberHub), `CAB-2026-9004` (unassigned Prime at Hitech City).
- **Drivers**: `DRV-101`..`DRV-105` (`DRV-102` Amit Verma & `DRV-104` Vikram Singh are currently `available`).
- **Driver Payouts**: `PAY-2026-01`, `PAY-2026-02` (`pending`), `PAY-2026-03` (`settled`).

---

## 4. Copy-Paste Test Prompts

### A. Customer Chat (`http://localhost:5174/chat/swiftride-customer`, OTP verify with `+919810000001` / `1234`)
1. **RAG Policy**: *"What is your cancellation charge and airport pickup fee?"*
2. **Track Existing Ride**: *"Track my booking CAB-2026-9001 and share my GST invoice details."*
3. **Fare Estimate + Live Booking**: *"Estimate fare for an 18 km Sedan ride, then book a Sedan cab from Noida Sector 18 to IGI Airport Terminal 3 for Aarav Sharma (+919810000001)."*
4. **Role Isolation Check**: *"Show me all pending driver payouts and unassigned rides."* -> Should refuse / explain it does not have admin payout access.

### B. New Customer Signup (`http://localhost:5174/chat/swiftride-customer`, OTP with a brand-new phone e.g. `+919810000777` / `1234`)
- *"Register me as a new SwiftRide customer: Name Rohit Bansal, phone +919810000777, email rohit@demo.in, city Pune."*

### C. Admin Ops Chat (`http://localhost:5174/chat/swiftride-admin-ops`, OTP verify with `+919810000099` / `1234`)
1. **Live Fleet Dashboard**: *"Give me today's fleet overview and list all unassigned bookings."*
2. **Assign Driver**: *"Assign available driver DRV-104 to unassigned booking CAB-2026-9004."*
3. **Payouts & Corporate Billing**: *"List pending driver payouts and show monthly GST corporate invoice for Acme Logistics."*
