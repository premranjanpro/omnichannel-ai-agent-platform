# Dual-Tenant Live Testing Guide (`tenant-test`)

Two isolated multi-sector tenants are provisioned and connected to:
- **Live LLM**: Superadmin Vault Groq (`groq` / `openai/gpt-oss-20b`, model ID `ff5f525e-a62c-416e-b6ac-9e45912e2aec`) with automatic fallback to Gemini 2.5 Flash & OpenRouter Free if Groq 8,000 TPM burst is hit
- **Modular Business API**: `http://business-api:8001` (internal Docker) / [http://localhost:8001/docs](http://localhost:8001/docs) (browser Swagger — 59 paths / 60+ endpoints across Cab, Hospital & 10 other industries)
- **Admin Dashboard**: [http://localhost:5173](http://localhost:5173)
- **Platform API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)

---

## Quick Access Summary

| Tenant | Sector | Admin UI Email (`pass: 12345678`) | Customer / Patient Chat URL (`OTP: 1234`) | Admin Ops Chat URL (`OTP: 1234`) |
| --- | --- | --- | --- | --- |
| **SwiftRide Cabs & Mobility** (`swiftride-cabs`) | Cab / Mobility | `owner@swiftride.in` <br> `ops.admin@swiftride.in` | [http://localhost:5174/chat/swiftride-customer](http://localhost:5174/chat/swiftride-customer) | [http://localhost:5174/chat/swiftride-admin-ops](http://localhost:5174/chat/swiftride-admin-ops) |
| **NovaCare Multispecialty Hospital** (`novacare-hospital`) | Hospital / HMS | `owner@novacare.in` <br> `medical.admin@novacare.in` | [http://localhost:5174/chat/novacare-patient](http://localhost:5174/chat/novacare-patient) | [http://localhost:5174/chat/novacare-admin-ops](http://localhost:5174/chat/novacare-admin-ops) |

---

## Important Testing Notes (2-Level Role Isolation)

1. **Admin UI (`http://localhost:5173`)**: Sign in with any tenant owner/admin email above and password `12345678` to inspect **Agents, Knowledge Bases, OpenAPI Tools, Flows, Customer Profiles, Live Chat Monitor, Human Handoff, OpenTelemetry Traces, and Eval Suites**.
2. **Public Chat (`http://localhost:5174/chat/<slug>`)**:
   - First-time chat asks for **Mobile Number / Email** and **OTP**. Use **OTP `1234`** (dev bypass active in local development).
   - **Why mobile matters**: Customer/Patient mobile (`+919810000001` / `+919820000001`) unlocks Customer/Patient tools & KBs, while Admin mobile (`+919810000099` / `+919820000099`) sets `audience_role="admin"`, unlocking Admin Ops tools & SOP KBs!
   - Even if you enter a **brand-new mobile number** on Customer/Patient chat, the AI can onboard & register the new user via `/api/cab/customers/register` or `/api/hospital/patients/register`.
3. **Reseeding / Resetting Data**:
   ```bash
   docker exec ai-agent-api python /app/projects/agent-platform-api/scripts/seed_real_test_tenants.py
   ```
   (Idempotent — safe to re-run anytime.)

---

## Detailed Tenant Playbooks
- [SwiftRide Cabs Playbook (`cab-tenant-swiftride.md`)](./cab-tenant-swiftride.md)
- [NovaCare Hospital Playbook (`hospital-tenant-novacare.md`)](./hospital-tenant-novacare.md)
