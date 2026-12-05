# Real-Time Omnichannel Inbox, Conditional WhatsApp CRM & Multi-Model AI Plan

> **Goal:** Upgrade the platform with (1) **Conditional WhatsApp Contacts & Inbox** (unlocked automatically when WhatsApp is connected via 1-Click or Manual, with `wacrm-app` human-readable error diagnostics), (2) **Flexible Global + Per-Tenant Multiple AI Models** (OpenAI, Gemini, Groq, Anthropic, OpenRouter, & Local Ollama/vLLM), (3) **Real-Time Bidirectional Public + WhatsApp Chat** (WebSocket sync where Visitor, AI, and Human Operator can all reply in real time with message quoting), and (4) **Full "Why This Reply?" Model & Reasoning Logs**.

---

## 1. Conditional WhatsApp CRM (`Contacts` + `Inbox`) & `wacrm-app` Reuse

### 1.1 Visibility Rule (Zero Clutter)
- **Before WhatsApp is Connected:** `Contacts` and `WhatsApp Inbox` tabs are **hidden/locked** in `admin-ui` (showing only a clean *"Connect Meta WhatsApp (1-Click or Manual) to unlock Contacts & WhatsApp Inbox"* card).
- **The Moment WhatsApp Is Connected (1-Click Embedded Signup OR Manual Connect):**
  - `GET /api/v1/channels/whatsapp` returns `active_count >= 1` -> **`Contacts`** and **`WhatsApp Inbox`** automatically appear in the sidebar/nav!

### 1.2 What We Port & Upgrade from `wacrm-app` (5 Levels Easier to Use)
| Feature | Source in `wacrm-app` | How We Make It 5x Better |
| :--- | :--- | :--- |
| **Plain-English Meta Error Explainer** | `src/lib/whatsapp/meta-error-explain.ts` | Port to Python (`error_explainer.py`) — maps cryptic Meta codes (`#100`, `#190`, `#131026`, `fbtrace_id`) to exact field-level fix hints (`"Check your Permanent Access Token"`, `"WABA ID mismatch"`) shown inline in red callouts! |
| **Channel Health & Diagnostics** | `src/lib/whatsapp/health-classifier.ts` | 1-click **"Test Connection"** button checking token validity, phone number status, & webhook subscription live. |
| **Auto Contact Dedup & CRM** | `src/lib/whatsapp/phone-utils.ts` + `022_contact_phone_dedup.sql` | Normalized E.164 `contacts` table (`tenant_id + phone` unique) — every inbound/outbound WhatsApp message auto-creates/updates the Contact with tags, last message, and unread count. |

---

## 2. Flexible Multi-Model AI Configuration (Global + Per-Tenant Multiple Models)

### 2.1 New `ai_model_configs` Table
- `id` (UUID)
- `tenant_id` (UUID **nullable** — `NULL` = **Global Platform Model** managed by Superuser `premranjan.pro@gmail.com`; non-null = **Tenant's Own Custom Model**)
- `display_name` (e.g., `"Fast Groq Llama 3.3"`, `"GPT-4o Reasoning"`, `"Local Ollama Qwen2.5"`)
- `provider` (`openai` | `gemini` | `groq` | `anthropic` | `openrouter` | `ollama` | `vllm` | `custom_openai_compat` | `mock`)
- `model_id` (e.g., `gpt-4o`, `gemini-2.5-flash`, `llama-3.3-70b-versatile`, `qwen2.5:14b`)
- `base_url` (optional; required for **Local/Self-Hosted** models like `http://localhost:11434/v1` or private GPU vLLM server)
- `vault_entry_id` (nullable FK to `SecretVaultEntry` — API key encrypted at rest; optional for local Ollama)
- `is_default`, `is_active`, `created_at`

### 2.2 How It Works for Superuser & Tenants
- **Superuser (`premranjan.pro@gmail.com`):** Adds & manages **Global Models** (e.g., platform default Gemini/OpenAI/Groq + self-hosted local GPU models). Every tenant can use these out of the box.
- **Any Tenant:** Can add **multiple own AI models** (their own OpenAI key, their own Groq key, their own Google Gemini key, or their own local/private endpoint) and pick any Global OR Tenant model per Agent (with optional fallback model!).
- **Agent Binding:** `agents` gets `model_config_id` (FK to `ai_model_configs`) + keeps `llm_provider`/`llm_model` fallback.

---

## 3. Unified Real-Time Chat & Inbox (Public Web + WhatsApp)

### 3.1 Same WhatsApp-Style Experience for Public Web Visitors
- Every visitor chatting on `public-chat-web` (`/chat/{public_slug}`) is tracked in `contacts` (with `channel="web_public"`, `external_id=session_id` or `verified_customer` phone/email) and `conversations`.
- Admin sees **two clean Inbox views** (or unified filter `All | WhatsApp | Public Web | Voice`):
  1. **Left Panel:** Live Contact / Visitor list (Name/Phone/Session, last message preview, unread badge, channel icon, `AI Active` vs `Human Takeover` pill).
  2. **Center Panel:** Real-time chat thread where **Visitor**, **AI Agent**, and **Human Operator** messages appear live!
  3. **Right Panel ("Why This Reply?" Inspector):** Click any AI reply to inspect exact model, reasoning, RAG sources, tools called, tokens, and latency!

### 3.2 Real-Time Bidirectional Sync (WebSockets)
- **WebSocket Hub (`app/realtime/ws_manager.py`):**
  - `WS /ws/public/{public_slug}?session_id=...` — Public chat visitor receives **AI replies AND Human Operator replies** in real time (zero polling!).
  - `WS /ws/inbox?token=...` — Tenant Admin / Operator receives **new visitor messages, WhatsApp messages, AI replies, and status changes** in real time!
- **Message-Level Reply / Quote (`reply_to_message_id`):**
  - Add `reply_to_message_id` (UUID nullable FK to `messages.id`) on `messages` table.
  - Both **End-Users** (`public-chat-web`) and **Operators/AI** (`admin-ui`) can click **"Reply"** on any specific message bubble to quote & respond to that exact message!

---

## 4. Full "Why This Reply?" Model & Reasoning Audit Log

Every assistant message stores structured `metadata_json`:
```json
{
  "model_config_id": "...",
  "model_scope": "global | tenant_byok | local_hosted",
  "provider": "groq",
  "model": "llama-3.3-70b-versatile",
  "reason_summary": "Answered using 2 RAG chunks from school_prospectus.pdf + Google Calendar book_appointment tool",
  "rag_citations": [{"filename": "school_prospectus.pdf", "page": 1, "score": 0.032}],
  "tools_executed": [{"tool": "google-calendar__book_appointment", "status": "confirmed", "ms": 140}],
  "cache_hit": false,
  "guardrail_checked": true,
  "input_tokens": 312,
  "output_tokens": 84,
  "latency_ms": 420
}
```
In `admin-ui` Inbox, clicking **"Inspect Reply"** on any message opens this full breakdown clearly in plain English.

---

## 5. Implementation Phases (Phase 18 → Phase 21)

1. **Phase 18 — Multi-Model AI Registry (`ai_model_configs` + Global & Tenant BYOK/Local Models):**
   - DB migration `0012_models_contacts_realtime.py` (`ai_model_configs`, `contacts`, `messages.reply_to_message_id`, `agents.model_config_id`).
   - Superuser APIs (`/api/v1/admin/models`) + Tenant APIs (`/api/v1/models`) supporting OpenAI, Gemini, Groq, Anthropic, OpenRouter, & Local Ollama/vLLM + live **"Test Model"** endpoint.
   - Wire `AgentRuntime` to resolve `model_config_id` (with Vault key decryption) and log full `reason_summary` + model scope in `messages.metadata_json`.
2. **Phase 19 — Conditional WhatsApp CRM (`Contacts` + `meta-error-explain` + Health Check):**
   - Port `wacrm-app`'s `meta-error-explain.ts` into `app/channels/whatsapp/error_explainer.py`.
   - Auto-upsert `contacts` on every WhatsApp & Public Web message; `/api/v1/contacts` & `/api/v1/channels/whatsapp/test-health`.
3. **Phase 20 — Real-Time WebSocket Hub + Bidirectional Inbox & Message Quoting:**
   - `WS /ws/public/{slug}` & `WS /ws/inbox` connection manager.
   - `reply_to_message_id` support in `PublicChat`, `OperatorReply`, and `AgentRuntime`.
4. **Phase 21 — 5x Easier `admin-ui` & `public-chat-web` Real-Time UX:**
   - **Conditional Sidebar:** `Contacts` & `WhatsApp Inbox` only appear when WhatsApp is connected.
   - **3-Column Live Inbox:** Visitor/Contact list + Real-Time Chat with Message Quote/Reply + **"Why This Reply?"** Model/RAG/Tool Inspector.
   - **AI Models Studio:** Superuser Global Models + Tenant Multi-Model Manager (Cloud + Local Ollama/vLLM).
   - **`public-chat-web`:** Real-time WebSocket updates + message quote/reply!
