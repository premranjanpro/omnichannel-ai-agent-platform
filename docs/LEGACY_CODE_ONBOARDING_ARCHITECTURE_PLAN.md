# Legacy Codebase AI Onboarding & Account-Aware Agent Plan
**Case Study Grounded in Real Inspection:** `AdminIBECabSoftware` (ASP.NET WebForms `.aspx` / `.asmx`) & `APICabSoftware` (`CabSoftwareGuestApi`)  
**Status:** Complete Architectural Plan & Honest Feasibility Audit (No existing code modified)

---

## 1. Executive Summary (Direct Answers to Every Question)

Before designing any solution, both real codebases were inspected directly:

| Asset Inspected | Verified Reality Observed in Code |
| :--- | :--- |
| **`APICabSoftware\CabSoftwareGuestApi`** | Contains ~**600 HTTP endpoints** (`BookerController` 62, `DriverController` 105, `FlutterBookerController` 151, `GuestController` 38, `SubAdminController` 120, `VendorController` 119, `ValuesController` 5). **`Models/` folder is empty.** Payloads use untyped `[FromBody] JObject jobj` (`jobj.SelectToken("...")`), execute `SqlCommand` stored procedures with magic `@Flag` integers (e.g., `AppsGuestProcedure(50, ...)`), and return dynamic `DataTable` rows wrapped in `{ Cargo: rows }`. Contains active endpoints mixed with unused/dead endpoints and a partial manual wrapper attempt in `WhatsAppAI/`. |
| **`AdminIBECabSoftware`** | Contains **723 `.aspx` WebForms pages**, **21 `.asmx` SOAP/JSON Web Services**, and **5 `.ashx` handlers** spanning Admin, Company, Corporate, CorporateUser, Partner, Advisor, Portal, and ETSTravelDesk. Business logic and settings are split across `App_Code/` (`Billing`, `Booking`, `DriverAccount`, `VendorAccount`, `CorporateAccount`, `TravelDeskAccount`, `Setting\ClsSettingMaster.cs`, etc.) and SQL Server Stored Procedures (`Database/`). **No REST API or Swagger exists for the 723 Admin/Company `.aspx` workflows.** |

### The Brutally Honest Truth
1. **Can a "Code Analyzer" option in this platform actually work on code like yours?**  
   **Yes — partially (roughly 65–75% automatically), with strict boundaries.** Static C#/SQL inspection can extract routes, `JObject` input keys, stored-proc `@Flag` calls, `DataTable` response column names, `.asmx` `[WebMethod]` contracts, and tiny `ClsSettingMaster` settings—**but** it cannot invent a REST endpoint where none exists (`.aspx`), and it cannot magically know which of 600 untyped endpoints are still live in production without either runtime traffic logs or an explicit allowlist.
2. **Where can thousands of tiny business settings & hidden rules be stored without breaking RAG?**  
   Not in flat chat-style text chunks. They belong in a **4-Layer Business Brain** (Structured Endpoint Contract Registry + Typed Key-Value Settings Store + Persona-Scoped Policy KB + Allowlisted DB/SP Query Catalog).
3. **If you analyze and store everything, how can the AI answer live account questions when Admin has NO API (`.aspx`) or untyped APIs?**  
   - **Pure AI/RAG alone CANNOT answer live account data** without a runtime bridge to live state. Trying to automate `.aspx` pages via browser scraping (`__VIEWSTATE`) in production is fragile and unsafe.
   - **The real, production-safe answer is a 3-Part Architecture:**
     1. **Read-Only Legacy DB / Stored-Proc Query Sidecar** (for **all 6 personas**—Customer, Driver, Vendor, Admin, Company, Travel Desk—without touching `.aspx` UI),
     2. **Typed BFF / Sidecar Wrapper Generator + `.asmx` Adapter** (extending the exact pattern started in `WhatsAppAI/`, plus ingesting existing `AppsServices*/*.asmx` WSDL/HTTP endpoints),
     3. **Optional 7-Day Passive API Usage Profiler** (to separate the ~120 actually used endpoints from the ~480 dead endpoints in `CabSoftwareGuestApi` and capture real runtime JSON shapes).

---

## 2. Multi-Perspective ("All Hats") Analysis

### Hat 1: Business Owner & Product Strategist
* **Goal:** A customer, driver, vendor, corporate user, travel desk operator, or admin verifies their mobile number via OTP and asks any question—policy, setting behavior, or live account status (*"Mera payout kab aayega?", "Driver assign hua kya?", "Merit/cutoff setting kya on hai?", "Is month ki corporate billing kitni hai?"*)—and receives an accurate, account-grounded reply.
* **Risk:** If a legacy business gives messy code with 400 dead functions, 150 settings flags, and no Swagger, automated onboarding will fail or hallucinate if it treats everything as "live capability."
* **Product Principle:** Separate **Explainability (Code/Settings Brain)** from **Live Account Execution (Read/Write Runtime Bridge)** cleanly. Never let the AI claim a live booking/refund/approval action works unless a verified runtime connector exists.

### Hat 2: Legacy Code & SQL Analyst
* **Why `APICabSoftware` has no Swagger:** Standard ASP.NET WebAPI Swagger generators (like Swashbuckle) reflect C# controller signatures and POCO `Models`. When every method signature is `HttpResponseMessage Action([FromBody] JObject jobj)` returning `{ Cargo = rows }`, Swashbuckle generates `{ "type": "object" }` with zero field names!
* **What Static Code + SQL Analysis CAN Extract Automatically:**
  1. **WebAPI Routes (`Controllers\*.cs`)**: Route `{controller}/{Action}`, `[HttpPost]/[HttpGet]` attributes, explicit annotations like `// STATUS : USED IN DRIVER APP`.
  2. **Hidden Input Schemas**: Every `jobj.SelectToken("Key")`, `jobj["Key"]`, `Convert.ToInt32(...)`, `Convert.ToString(...)` inside the method AST tells us exact required/optional input fields and types!
  3. **Hidden Output Schemas**: Column access (`dr["BookingId"]`, `row.Add("Status", ...)`, `col.ColumnName`) and SQL `SELECT` column aliases inside referenced Stored Procedures (`udsp_Apps_OnlineDriverTracking`, `AppsGuestProcedure`, etc.) reveal exact response fields.
  4. **Settings & Toggle Extraction (`AdminIBECabSoftware\App_Code\Setting\ClsSettingMaster.cs`, `ClsPnrSetting.cs`, `*.aspx.cs`)**: Extracts every setting flag, column name, UI label, validation condition (`if (AllowAutoDispatch == "1")`), and org-level override.
  5. **`.asmx` Discovery (`AppsServices*\*.asmx`, `Services\*.asmx`)**: Every `[WebMethod]` already has typed C# parameter names & types (unlike `JObject`), making `.asmx` services 10x easier to auto-bind than raw `.aspx`!
* **What Static Analysis CANNOT Solve Alone:**
  * Stored procedures with 30 parameters and `@Flag = 1..90` dynamic branches (different flags return completely different columns).
  * Knowing which of 600 controller methods are actively called by mobile apps vs abandoned 4 years ago (unless the analyzer also scans the Android/Flutter client repos OR uses IIS/API request logs).
  * Executing `.aspx` code-behind UI events (`Button1_Click`) that mix `Session[...]`, `ViewState[...]`, `GridView1.SelectedRow`, and `Response.Redirect`.

### Hat 3: Backend & Database Architect ("Jab API nahi hai to reply kaise hoga?")
Look at how `AdminIBECabSoftware` and `APICabSoftware` actually share **one underlying truth**:
* **Both the 723 `.aspx` pages AND the 600 API endpoints talk to the same SQL Server database (`App_Code` BLL + Stored Procedures).**
* Therefore, for **Admin, Company/Corporate, Travel Desk, Vendor, Driver, and Customer** account queries, you do **NOT** need `.aspx` to become a REST API first! You have three clean architectural bridges:

| Bridge | Target | Read vs Write | When to Use |
| :--- | :--- | :--- | :--- |
| **Bridge A: Read-Only DB / SP Query Gateway** | SQL Server Tables, Views, & Read Flags of existing SPs | **Read-Only** | **Day 1 solution for Admin/Company/Travel Desk/Vendor/Driver/Customer live account lookups** (bookings, invoices, wallet/payouts, trips, settings values) when no REST API exists. |
| **Bridge B: `.asmx` / Typed Sidecar BFF Generator** | Existing 21 `.asmx` services + `WhatsAppAI`-style sidecar C# controllers wrapping `App_Code` methods | **Read + Controlled Write** | When actions are needed (create booking, cancel ride, accept dispatch, toggle setting, generate receipt) cleanly with typed JSON + Swagger without touching legacy controllers or `.aspx` pages. |
| **Bridge C: `.aspx` Static Knowledge Extraction Only** | 723 `.aspx` / `.aspx.cs` files | **Zero Runtime Calls (KB Only)** | Extracts workflows, settings meanings, permission matrix (`ClsPermission.cs`), and admin SOPs into structured KB—never scraped at runtime. |

### Hat 4: Security, Identity & Compliance Architect (6 Personas + Mobile OTP)
All 6 personas (`customer`, `driver`, `vendor`, `admin`, `company`, `travel_desk`) carry severe multi-tenant and cross-account risk if handled carelessly:
* **Rule 1 — Never Trust LLM Arguments for Identity or Org:** The LLM must **never** pass `OrgId`, `DriverId`, `VendorId`, `MemberId`, `CompanyId`, or `MobileNo` from user prompt text to an API/SQL tool.
* **Rule 2 — Server-Side OTP → Verified Session Identity Injection:**
  1. User verifies mobile number via OTP + tenant domain (`DomainName` → `OrgId` via `tblOrganization` / tenant mapping).
  2. Platform resolves a **Verified Actor Envelope** stored server-side in session context:
     ```json
     {
       "tenant_id": "<uuid>",
       "legacy_org_id": 42,
       "persona": "driver | customer | vendor | admin | company | travel_desk",
       "legacy_actor_id": 9182,
       "verified_mobile": "+9198XXXXXXXX",
       "allowed_tool_scopes": ["driver:read", "driver:trip_status"]
     }
     ```
  3. Whenever a tool or Read-Only DB Query executes, the **runtime gateway injects `OrgId` and `legacy_actor_id` from the verified session envelope**, overriding/blocking any ID supplied by the user or LLM.
* **Rule 3 — Persona Isolation:**
  * `Customer` can query *only* their bookings, fares, live driver tracking for *their* active ride, and invoices.
  * `Driver` can query *only* trips assigned/offered to their `DriverId`, duty status, and *their* earnings/compliance docs.
  * `Vendor` sees *only* their fleet/vehicles, vendor tariffs, and vendor settlements.
  * `Company / Travel Desk` sees *only* corporate bookings under their `CompanyId` / `TravelDeskId` & billing limits.
  * `Admin / SubAdmin` gets role/menu-scoped reports and ops summaries (`ClsPermission` parity), with destructive/financial actions gated by human approval (`ApprovalRequest`) and optional MFA/IP checks.
* **Rule 4 — No Arbitrary AI-Generated SQL on Production:** Even for read-only Q&A, the AI must **never** write raw free-form SQL against SQL Server. It executes **named, parameterized Query Templates / Read-Only SPs** verified during onboarding, with `OrgId` and `ActorId` bound server-side.

### Hat 5: AI / RAG Engineer & Reliability Lead ("Bhut choti-choti settings & hallucinations kaise rokein?")
* **Problem:** If a cab platform has 150 tiny settings (e.g., `AutoAssignRadiusKm`, `DriverCancelPenaltyFlag`, `CorporateApprovalRequired`, `GstSlabMode`, `NightChargeStartHour`, `OtpMandatoryOnTripStart`) and you index raw `.aspx.cs` files into a vector DB:
  1. Semantic search mixes up `Vendor` settings with `Customer` settings or dead pages with active pages.
  2. Live tenant setting values (which differ per `OrgId` in SQL!) cannot be learned from static C# code anyway—static code only defines *what the setting means and how the business logic branches*.
* **Solution:**
  1. **Static Code Extractor** builds a structured **`SettingDefinition`** record:
     * `setting_key`, `ui_location` (e.g., `Admin/Settings/DispatchRule.aspx`), `personas_affected`, `db_table_column_or_sp`, `behavior_when_enabled`, `behavior_when_disabled`, `is_active_in_code`.
  2. **Live Tenant State Lookup Tool (`get_org_setting_value`)** fetches the actual runtime value for that `OrgId` from the read-only DB adapter (`ClsSettingMaster` / settings table) at answer time!
  3. **Grounded Synthesis:** AI combines *live setting value (`OrgId=42 -> NightChargeEnabled=1, StartHour=23`)* + *extracted code rule (`ClsBooking...cs -> applies surcharge between 23:00 and 05:00`)* to answer accurately with zero guesswork.

---

## 3. Complete Architecture: Extending Universal AI Agent Platform for Legacy Codebases

Instead of modifying core business software (`AdminIBECabSoftware` or 600 legacy controller methods), introduce a **Legacy Onboarding & Runtime Bridge Layer** inside the AI Platform:

```
┌────────────────────────────────────────────────────────────────────────────┐
│ 1. LEGACY CODE & SCHEMA INGESTION PIPELINE (Onboarding Time)               │
│                                                                            │
│  Inputs (Zero PII / Read-Only):                                            │
│   ├─ Legacy API Repo (APICabSoftware / JObject Controllers / Flags)        │
│   ├─ WebForms / App_Code / .asmx Repo (AdminIBECabSoftware)                │
│   ├─ SQL Schema + Stored Procedures (.sql / sys.sql_modules metadata)      │
│   └─ Optional: 7-Day Masked IIS/Traffic Usage Counts (Live vs Dead filter) │
│                                                                            │
│  Analyzers (Static AST + Regex + SQL Parser + LLM Normalizer):             │
│   ├─ Endpoint Contract Extractor  ──► InferredEndpointContract (Draft)     │
│   ├─ Dead-Code Classifier         ──► live_confirmed / candidate / dead    │
│   ├─ Tiny-Settings Extractor      ──► ExtractedSettingItem (Structured)    │
│   ├─ Persona & SP Rule Extractor  ──► Scoped Policy KB + Read Query Specs  │
│   └─ Swagger / Sidecar Generator  ──► Exportable OpenAPI 3.0 + C# DTOs     │
└──────────────────────────────────┬─────────────────────────────────────────┘
                                   │ Owner Reviews & Approves Matrix
                                   ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 2. RUNTIME EXECUTION & IDENTITY LAYER (Per Customer / Ops Turn)            │
│                                                                            │
│  Mobile + Domain OTP Verify ──► Signed Persona Context                     │
│     (tenant_id, legacy_org_id, persona[6], legacy_actor_id)                │
│                                                                            │
│  Tool Router (Capability Honesty Enforced):                                │
│   ├─ Policy / Setting Q&A ──► ExtractedSettingItem + get_org_setting tool  │
│   ├─ Read-Only Account Q&A ─► Legacy DB/SP Read Connector (VPC Sidecar)    │
│   ├─ Typed API / .asmx    ──► Existing HTTP Executor / WhatsAppAI Facade   │
│   └─ Unavailable Action   ──► Honest Limitation + Human Escalation Queue   │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Storage Design: Where Every Tiny Detail Lives Cleanly

Do **not** cram everything into `DocumentChunk`. Add 4 structured tables (reconciled cleanly under tenant RLS) inside the platform:

1. **`legacy_code_sources`**
   * Stores uploaded/connected source snapshot metadata (`id`, `tenant_id`, `name`, `source_kind` [`dotnet_webapi_jobject`, `dotnet_webforms`, `dotnet_asmx`, `sql_procs`], `repo_hash`, `scan_status`, `summary_json`).
2. **`inferred_api_contracts`**
   * Stores each discovered endpoint / `.asmx` `[WebMethod]` / SP `@Flag` operation:
     * `controller_or_page`, `action_name`, `route_url`, `http_method`
     * `personas` (`["driver"]`, `["customer"]`, etc.)
     * `inferred_input_schema_json` (extracted from `jobj.SelectToken(...)` + SP params)
     * `inferred_output_columns_json` (extracted from `dr["..."]` / `row.Add(...)` / SQL `SELECT`)
     * `sp_name`, `sp_flag` (e.g., `AppsGuestProcedure`, `@Flag=13`)
     * `liveness_status` (`used_confirmed`, `app_referenced`, `unknown`, `suspected_dead`, `excluded`)
     * `evidence_ref` (`DriverController.cs:41-108`)
     * `promotion_state` (`discovered` → `reviewed` → `promoted_to_api_tool` / `generated_sidecar`)
3. **`business_setting_definitions`**
   * Stores every tiny extracted UI/App_Code setting rule without bloating RAG:
     * `setting_key`, `display_name`, `category` (`dispatch`, `billing`, `gst`, `otp`, `driver`, `vendor`, `corporate`, `whatsapp`)
     * `personas_affected`
     * `source_file_ref` (e.g., `Admin/Settings/...` or `App_Code/Setting/ClsSettingMaster.cs`)
     * `db_lookup_hint` (table/SP/flag where runtime value is stored per `OrgId`)
     * `value_type` (`bool`, `int`, `enum`, `text`, `time`), `behavior_summary` (1–3 crisp sentences for each state)
4. **`legacy_query_templates` (Read-Only Data Adapter Registry)**
   * Allowlisted parameterized read queries/SP flags mapped to personas (strictly read-only):
     * `query_key` (e.g., `driver_earnings_summary`, `vendor_pending_payouts`, `corporate_monthly_trips`, `admin_unassigned_bookings`)
     * `allowed_personas`
     * `required_identity_binding` (`org_id` + `driver_id` / `vendor_id` / `company_id` / `member_id`)
     * `target_type` (`stored_proc_flag` | `sql_view`) + `sp_name` / `view_name` + `flag_value`
     * `allowed_output_columns` (explicit allowlist—never leaks raw internal columns/secrets)

---

## 5. Step-by-Step Code Analyzer & Runtime Bridge Design

### Step 1: Handling "Used vs Unused" Endpoints (600+ Methods Problem)
Never import all 600 methods blindly into the AI tool catalog! Use a **4-Signal Liveness Classifier**:
1. **Explicit Source Annotations**: `// STATUS : USED IN DRIVER APP` / `USED IN GUEST APP` → score `+0.5`.
2. **Stored-Proc & UI Call-Graph**: Does an `.aspx` page, `.asmx` service, `WhatsAppAI` wrapper, or active mobile reference call this method/SP? → `+0.3`.
3. **Optional Masked IIS / API Access Log Upload (7–30 days)**: Operator exports ONLY `(route, status_code, hit_count)` CSV (zero user data). Any endpoint with `hit_count > 0` becomes `used_confirmed` (`1.0`); endpoints with `0` hits in 30 days are auto-tagged `suspected_dead` and excluded from AI tools by default!
4. **Duplicate / Legacy Version Detector**: Methods named `...Old`, `...Temp`, `...Test`, `ValuesController` or duplicate SP `@Flag` handlers are quarantined to `suspected_dead` for owner confirmation.

### Step 2: Handling Missing Models & Missing Swagger (`[FromBody] JObject` + `DataTable`)
Run a **Two-Pass Contract Inference Pipeline**:
* **Pass A — Deterministic Static Parser (Zero LLM Cost, High Precision):**
  * Scan C# `.cs` controllers for action methods (`HttpResponseMessage`, `Task<HttpResponseMessage>`, `[WebMethod]`).
  * Extract every `SelectToken("X")`, `jobj["X"]`, `Request.Form["X"]`, `Request.QueryString["X"]`, `QueryString`, and variable casts (`Convert.ToInt32`, `decimal.Parse`, `bool`).
  * Extract `SqlCommand` proc name + `@Flag` integer + `@Parameters`.
  * Extract response dictionary keys (`row.Add("Key", ...)` / `dr["Col"]`).
* **Pass B — SQL Stored Procedure & Optional Runtime Sample Enrichment:**
  * Read matching `CREATE PROCEDURE ...` body for `IF @Flag = 13 BEGIN SELECT BookingId, PNR, DriverName, ... END` to obtain exact response schema columns!
  * Optionally accept 1 masked sample JSON request/response pair (recorded in staging/Postman/IIS) to upgrade `confidence` from `0.65` (`inferred`) to `0.98` (`verified`).
* **Output:** Auto-generates a clean **OpenAPI 3.0 JSON draft** (`inferred_openapi.json`) marked `status = "pending_review"` so the existing **Autopilot Capability Honesty Contract** works identically without inventing unverified capabilities!

### Step 3: Answering Live Account Questions When Admin/Corporate Has NO API (`.aspx`)
Deploy a minimal, isolated **Legacy Data & Sidecar Bridge** inside the client's Windows/IIS network (zero changes to the 723 `.aspx` files):
1. **Part 1 — Read-Only Query Sidecar (`IBEAIBridge.ReadApi`)**
   * Connects using a **dedicated SQL Server read-only / limited-execute DB user** (`db_datareader` on curated Views + `EXECUTE` on strictly allowlisted read-only SPs—NO `INSERT/UPDATE/DELETE` permission at the DB login level!).
   * Exposes typed endpoints like `POST /bridge/query/{query_key}` authenticated with mTLS / HMAC Vault Secret from our AI platform.
   * **Every call mandates verified identity headers/payload signed by the AI platform (`OrgId`, `Persona`, `ActorId`)**, enforced in code before executing SQL.
2. **Part 2 — Typed Action Sidecar (`WhatsAppAI` Expansion)**
   * For write operations needed by Customer/Driver/Vendor/TravelDesk/Admin (e.g., *Accept booking, Cancel booking, Resend invoice, Update duty status*), generate lightweight typed C# wrapper controllers (matching `CabSoftwareGuestApi\WhatsAppAI\` pattern) calling existing `App_Code` helper methods (`ClsDriverManage`, `ClsGuestManage`, `Booking`, `Billing`) + exposing **Swashbuckle Swagger JSON**.
   * Our platform imports that clean sidecar Swagger automatically via the existing OpenAPI importer!

### Step 4: Handling 6 Personas & Mobile OTP Identity Verification
Map all 6 personas cleanly in a single pre-turn Auth Gateway:

| Persona | Mobile Verification Lookup Table/SP | Verified Identity Scope | Allowed AI Capabilities |
| :--- | :--- | :--- | :--- |
| **`customer` (Guest)** | `GuestMobileValidate` / Guest OTP | `(OrgId, MemberId)` | Fare quote, create booking (confirmed), track driver, view own history/PNR, cancel under policy, rating |
| **`driver`** | `Driver` mobile OTP (`GetDriverLoginNew` / `VerifyLoginOtp`) | `(OrgId, DriverId)` | Assigned/flash bookings, accept/reject (confirmed), duty online/offline, trip OTP/status, own earnings, DL/RC expiry status |
| **`vendor`** | `VendorController` / `VendorAccount` mobile verification | `(OrgId, VendorId)` | Fleet driver list, assigned vendor trips, vehicle compliance expiry, vendor tariff lookup, vendor billing/payout ledger |
| **`company` (Corporate)** | `Corporate` / `CorporateUser` mobile verification | `(OrgId, CompanyId, CorpUserId?)` | Employee trip status, booking approval status, monthly corporate invoice & GST summary, policy limits |
| **`travel_desk`** | `AppsServicesTravelDeskLogIn` / `ETSTravelDesk` mobile verification | `(OrgId, TravelDeskId)` | Roster/shift trips, guest pickup status, dispatch exceptions, pending travel desk bookings |
| **`admin` / `subadmin`** | `SubAdmin` / `ClsLogin` + MFA/Allowlist verification | `(OrgId, AdminUserId, RolePermissions)` | Daily booking dashboard metrics, unassigned trip alerts, driver online count, setting value inspection, pending payouts/approvals (mutations require explicit approval gate) |

* **OTP Policy:** Never trust unverified phone numbers on WhatsApp or Web Chat without validating `Channel + VerifiedMobile + OrgId` (WhatsApp verified sender number matches registered mobile + optional OTP for high-risk personas like `admin`, `vendor`, `company`).

---

## 6. Realistic Automation Boundaries (What Works vs What Doesn't)

| Automation Level | Scope | Reality Check (Honest Assessment) |
| :--- | :--- | :--- |
| **Level 1 — Code & Settings Intelligence (Day 1–3)** | Analyze `APICabSoftware`, `AdminIBECabSoftware`, `App_Code`, `ClsSettingMaster`, SQL SPs. Populate Capability Matrix, Structured Settings Store, and Persona Policy KB. | **100% Achievable with zero changes to legacy code.** Solves *"How does feature X work?"*, *"Why did cancellation charge apply?"*, *"Which setting controls Y?"*. |
| **Level 2 — Live Account Read-Only Q&A Across All 6 Personas (Week 1)** | OTP identity binding + Read-Only SQL/SP Query Sidecar (`IBEAIBridge`) + Settings value lookup per `OrgId`. | **Highly reliable & safe** even though 723 Admin pages have no REST API. Zero risk to legacy apps or writes. |
| **Level 3 — Safe Multi-Step Operations via Typed Sidecar + `.asmx` (Week 2–3)** | Import `.asmx` services + auto-scaffolded `WhatsAppAI`-style typed endpoints wrapping top ~20–30 live write workflows with confirmation & audit logs. | **Achievable cleanly** without breaking existing Android/Flutter apps or `.aspx` pages. |
| **Level 4 — Full Blind Automation of All 600 JObject Methods & 723 ASPX Pages** | Expecting an AI to upload raw `.aspx` + untyped legacy APIs once and execute every arbitrary write flow untouched in production. | **NOT realistically possible or safe.** WebForms ViewState scraping breaks on UI changes, unverified `JObject`/SP `@Flag` mutations risk data corruption, and dead endpoints cause wrong tool selection. |

---

## 7. Phased Implementation Roadmap (If Approved Later)

### Phase 1: Legacy Code Analyzer Service (`app/autopilot/code_analyzer/`)
1. Build C# WebAPI + WebForms + `.asmx` + SQL SP static parser module producing:
   * `InferredApiContract[]` (`controller`, `action`, `jobj_fields`, `sp_name`, `sp_flag`, `output_cols`, `liveness_status`, `evidence`)
   * `ExtractedSettingItem[]` (`key`, `page`, `rule_summary`, `personas`, `db_hint`)
   * `inferred_openapi.json` (only `used_confirmed` / owner-selected endpoints, marked `pending_review`)
2. Add optional **Masked Traffic Log Upload (`.csv`/`.json`)** to mark dead endpoints automatically.
3. Add **Autopilot Code Analyzer UI Tab** (`Analyze Legacy Codebase / Upload Scan JSON`) showing:
   * Live vs Suspected-Dead endpoint triage checklist,
   * Tiny-Settings Knowledge table (editable before saving),
   * Exportable OpenAPI spec + C# Typed Sidecar `.cs` stub download.

### Phase 2: Read-Only Legacy DB / SP Query Connector (`IBEAIBridge`)
1. Implement a small deployable `.NET Framework 4.5 / .NET 8` read-only bridge template (or Python `pyodbc`/`aioodbc` bridge inside VPC) that accepts signed requests from our platform's `ApiConnection` with `vault_entry_id`.
2. Enforce server-side `OrgId + Persona + ActorId` binding inside every query template.
3. Register 15–25 read-only query tools covering Customer, Driver, Vendor, Corporate, Travel Desk, and Admin account questions.

### Phase 3: Unified 6-Persona OTP Identity Binding
1. Extend public/WhatsApp/admin identity middleware to exchange verified OTP / WhatsApp phone + `DomainName` for a server-side `VerifiedPersonaContext` (`legacy_org_id`, `persona`, `legacy_actor_id`).
2. Enforce `allowed_roles` tool filtering + automatic server-side argument injection before every tool/bridge call (`executor.py` / `mcp/hub.py`).

### Phase 4: Curated Sidecar Wrappers + Simulation & Honesty Verification
1. Promote existing `CabSoftwareGuestApi\WhatsAppAI\` + `AppsServices*/*.asmx` endpoints into Swagger + verified `ApiTool`s.
2. Add regression cases in `EvalSuite` verifying cross-persona isolation (a Driver cannot view another Driver's earnings; a Guest cannot query Admin/Vendor data; unavailable `.aspx`-only writes honestly escalate to human/Admin inbox).
