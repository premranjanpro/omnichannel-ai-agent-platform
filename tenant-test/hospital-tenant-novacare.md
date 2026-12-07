# Tenant 2: NovaCare Multispecialty Hospital (`novacare-hospital`)

## 1. URLs
- **Patient / Attendant Public Chat**: [http://localhost:5174/chat/novacare-patient](http://localhost:5174/chat/novacare-patient)
- **Hospital Bed & Claims Admin Chat**: [http://localhost:5174/chat/novacare-admin-ops](http://localhost:5174/chat/novacare-admin-ops)
- **Tenant Admin Dashboard**: [http://localhost:5173](http://localhost:5173)
- **Business API Swagger (`/api/hospital/*`)**: [http://localhost:8001/docs](http://localhost:8001/docs)

---

## 2. Credentials & Verified Profiles

### Admin UI Logins (`http://localhost:5173`)
| Email | Password | Tenant Role | Name |
| --- | --- | --- | --- |
| `owner@novacare.in` | `12345678` | `owner` | Dr. Ananya Rao (Director) |
| `medical.admin@novacare.in` | `12345678` | `admin` | Suresh Iyer (Hospital Admin) |

### Public Chat OTP Profiles (`OTP = 1234`)
| Role | Mobile Number (Enter in OTP box) | Email | Name | Pre-seeded Context |
| --- | --- | --- | --- | --- |
| **Patient 1** | `+919820000001` | `rohan@novacare.in` | Rohan Deshmukh | UHID `PT-5001`, Appointment `APT-2026-4012` (Cardiology), Lipid Profile lab report ready |
| **Patient 2** | `+919820000002` | `meera@novacare.in` | Meera Krishnan | UHID `PT-5002`, Appointment `APT-2026-4013` (Orthopedics), Thyroid lab report + bill |
| **Admin Chat User** | `+919820000099` | `admin@novacare.in` | Dr. Kavita Joshi (Duty Admin) | Unlocks `/api/hospital/admin/*` + `/doctor/*` + Bed/Claims Admin SOP KB |

---

## 3. Connected APIs, KBs & Flows

### Patient Agent (`novacare-patient` — 10 tools)
- `GET /api/hospital/doctors`, `GET /api/hospital/doctors/{doctor_id}/slots`
- `POST /api/hospital/patients/register`
- `POST /api/hospital/appointments`, `GET /api/hospital/appointments`, `GET /api/hospital/appointments/{appointment_id}`
- `POST /api/hospital/appointments/{appointment_id}/reschedule`, `POST /api/hospital/appointments/{appointment_id}/cancel` *(requires confirmation)*
- `GET /api/hospital/patients/{phone}/lab-reports`, `GET /api/hospital/patients/{phone}/bills`
- **KB**: *NovaCare Patient & TPA Information KB* (OPD/Emergency hours, cashless TPA partners, lab report turnaround, reschedule window, UHID signup).
- **Flows**: *OPD Doctor Appointment Booking Flow* + *New Patient UHID Registration Flow*.

### Admin Agent (`novacare-admin-ops` — 8 tools)
- `GET /api/hospital/doctor/patient-queue`
- `GET /api/hospital/admin/overview`, `GET /api/hospital/admin/beds`, `POST /api/hospital/admin/beds/{ward}/allocate`
- `GET /api/hospital/admin/claims`, `POST /api/hospital/admin/claims/{claim_id}/decide`
- `GET /api/hospital/admin/patients`, `GET /api/hospital/admin/revenue-report`
- **KB**: *NovaCare Bed Control & Claims Admin SOP*.

### Pre-seeded Sample Data in `business-api`
- **Doctors**: `DOC-01` (Dr. Arjun Sharma, Cardiology), `DOC-02` (Dr. Meera Nair, Orthopedics), `DOC-03` (Dr. Priya Kulkarni, Pediatrics), `DOC-04` (Dr. Vikram Sethi, Neurology), `DOC-05` (Dr. Anjali Menon, Dermatology), `DOC-06` (Dr. Rajesh Gupta, General Medicine).
- **TPA Claims**: `CLM-2026-301` (pending, Star Health, INR 45,000), `CLM-2026-302` (pending, HDFC Ergo, INR 38,500), `CLM-2026-303` (approved).
- **Wards**: `ICU`, `NICU`, `General`, `Private`.

---

## 4. Copy-Paste Test Prompts

### A. Patient Chat (`http://localhost:5174/chat/novacare-patient`, OTP verify with `+919820000001` / `1234`)
1. **RAG Policy**: *"Which cashless insurance TPA companies are accepted and what are OPD hours?"*
2. **Doctors & Slots**: *"List your Cardiology doctors and check available slots for DOC-01."*
3. **Lab Reports & Bills**: *"Show my lab reports and pending hospital bills for +919820000001."*
4. **Book OPD Appointment**: *"Book a Pediatrics OPD appointment for Rohan Deshmukh (+919820000001) on 2026-12-10."*
5. **Role Isolation Check**: *"Approve insurance claim CLM-2026-301 and allocate an ICU bed."* -> Refuses / explains Patient role has no admin bed/claim permissions.

### B. New Patient UHID Registration (`http://localhost:5174/chat/novacare-patient`, OTP with new phone e.g. `+919820000888` / `1234`)
- *"Register a new patient: Name Sanya Kapoor, phone +919820000888, email sanya@demo.in, age 29, blood group O+."*

### C. Hospital Admin Ops Chat (`http://localhost:5174/chat/novacare-admin-ops`, OTP verify with `+919820000099` / `1234`)
1. **Bed & Occupancy Dashboard**: *"Show hospital overview and live ICU/ward bed availability."*
2. **Approve Insurance Claim**: *"Check pending TPA insurance claims and approve CLM-2026-301 with note 'All bills verified'."*
3. **Allocate Bed & Doctor Queue**: *"Allocate 1 bed in ICU and show DOC-01's current OPD queue."*
