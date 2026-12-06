# Tenant Setup & Operations Help Guide

This guide explains **every feature, button, plugin, and workflow** in the Universal AI Agent Platform in clear step-by-step English so any business owner can go live in minutes.

---

## 1. 5-Minute Quick Start (New Tenant Setup)
1. **Create Your Workspace:** Sign up at the workspace login page (`01-auth-workspace.jpg`). Every workspace is isolated by `tenant_id`.
2. **Setup Business Wizard:** Click **Setup Business Wizard** at the top of the Dashboard (`07-business-onboarding.png`).
   - Enter your **Business Name**, **Industry** (`cab`, `hospital`, `ecommerce`, `salon`, `hotel`, `school`), **Timezone**, and **Language**.
   - Click any **1-Click Industry Template** to auto-create your starter Public Agent, Policy Knowledge Base, and Customer Roles.
   - To switch industries later (for example, from E-Commerce to Salon), click **Business: \<industry\> • Switch Industry / Template** at the top of your dashboard.

| Workspace Sign In | 1-Click Business Onboarding Wizard |
| :---: | :---: |
| ![Workspace Sign In](screenshots/01-auth-workspace.jpg) | ![Business Onboarding Wizard](screenshots/07-business-onboarding.png) |

---

## 2. AI Models (Platform Default vs Your Own Key)
- **Zero-Click Default:** New tenants automatically inherit the Superadmin's active **Public Default Model** (e.g., Google Gemini 2.5 Flash or Groq) on newly created and cloned agents.
- **Bring Your Own Key (BYOK):** Open **2. Agents & Flows → AI Models** → click **+ Add AI Model** → select OpenAI, Groq, Gemini, Anthropic, OpenRouter, or Local Ollama/vLLM → paste your API key → click **Set Active Default**.
- **Active / Inactive Toggle:** You can activate or deactivate your own BYOK models anytime.
- **Error Handling:** Global platform keys show a clean fallback message on outages; your own BYOK keys show the exact LLM provider error message so you can immediately spot quota or key issues.

---

## 3. RAG Knowledge Base (Works Without Any External APIs)
Your agents work **100% on RAG alone** even if you never connect a Business API:
1. Open **1. Integrations & Data → RAG Knowledge** (`03-rag-knowledge.jpg`).
2. **Quick Option:** Click **+ Copy & Add** on a **Ready-Made Knowledge Base Template** for your industry.
3. **Custom Option:** Click **+ Add RAG Group**, choose an **Audience Role** (`all`, `customer`, `driver`, `associate`), and upload PDF/DOCX/TXT/MD/CSV/JSON files or paste a public Website URL.
4. Click **Upgrade to Live Embeddings** if a live Gemini/OpenAI key is configured for higher semantic accuracy.
5. Attach the Knowledge Base to your agent under **Agents & Playground → Edit → 3. Knowledge**.

![Role-Scoped RAG Knowledge](screenshots/03-rag-knowledge.jpg)

---

## 4. Connecting Business APIs (Swagger / OpenAPI) & MCP Servers
1. Open **1. Integrations & Data → Business APIs** (`05-plugins-business-apis.jpg`).
2. Click **+ Import Swagger / OpenAPI** → paste your OpenAPI URL or upload `.json`/`.yaml` → select endpoints → Import.
3. Click **Configure Credentials** to save `Bearer`, `API Key`, `Basic`, or `OAuth2` secrets encrypted in the Tenant Vault.
4. Endpoints are auto-grouped into `search`, `booking`, `lookup`, `cancellation`, and `payment` capability groups.
5. Click **Test API** to run a sandbox test, and click **Integration Health** to verify tested/approved counts.
6. For MCP Servers (`Streamable HTTP` or `SSE`), open **1. Integrations & Data → Plugins & MCP**.

![Plugins & Business APIs](screenshots/05-plugins-business-apis.jpg)

---

## 5. Marketplace Plugins Reference (Every Built-In Plugin)

| Plugin | Required Credentials | What It Does When Enabled |
| :--- | :--- | :--- |
| **Google Calendar** (`google-calendar`) | `access_token`, `calendar_id` | Lists events, checks availability, books appointments, reschedules, and cancels slots |
| **Gmail** (`gmail`) | `access_token`, `sender_email` | Searches emails, reads threads, creates drafts, and sends follow-up emails |
| **Razorpay Payments** (`razorpay-payments`) | `key_id`, `key_secret` | Generates `/pay/{short_code}` checkout links & cards inside customer chat |
| **Stripe Global Payments** (`stripe-payments`) | `secret_key` | Creates Stripe checkout sessions for global payments |
| **Twilio SMS & Alerts** (`twilio-sms`) | `account_sid`, `auth_token`, `from_number` | Sends outbound SMS booking confirmations and follow-up alerts |
| **HubSpot CRM** (`hubspot-crm`) | `access_token` | Creates HubSpot deals automatically for qualified leads |
| **Zoho CRM** (`zoho-crm`) | `oauth_token`, `org_id` | Upserts leads and contacts into Zoho CRM |
| **Slack Team Alerts** (`slack-alerts`) | `webhook_url` | Sends real-time Slack notifications on hot leads or escalations |
| **Shopify E-Commerce** (`shopify-store`) | `shop_domain`, `admin_access_token` | Looks up live Shopify orders and shipping status |
| **Outbound Webhook** (`webhook-action`) | `webhook_url` | Sends custom JSON webhooks to Zapier, n8n, or your backend |

---

## 6. Multi-Agent Studio, Visual Flows & Lead-to-Payment
1. Open **2. Agents & Flows → Agents & Playground**.
2. Clone any **Ready-Made Platform Agent Template** (`+ Copy & Add to Account`)—your business name is automatically filled in.
3. Click **Edit** to configure:
   - **1. Persona:** Name, Public vs Internal mode, Tone, Primary Goal, Guardrails.
   - **2. Capabilities:** Restrict which API/MCP/Plugin tools this agent can call.
   - **3. Knowledge:** Attach one or more Knowledge Bases.
   - **4. Models:** Fast model (greetings/FAQs) vs Deep model (complex tool calls).
   - **5. Schedule:** Optional background schedule & daily budget cap.
4. Click **Test Chat** to verify RAG citations and tool calls in the Playground, then click **Publish** (or **Rollback** anytime).
5. In **Flow Builder** (`04-flow-builder.jpg`), clone a Ready-Made Flow Template or design custom step-by-step graphs.
6. **Lead-to-Payment:** Agents automatically qualify leads (`capture_and_analyze_lead`), schedule follow-ups (`schedule_followup`), ask clarifying questions if booking inputs are missing, execute your Business API, and send a `/pay/{short_code}` checkout card (`create_dynamic_payment_link`).

| Visual Flow Builder | Public Web Chat & Rich UI Checkout |
| :---: | :---: |
| ![Visual Flow Builder](screenshots/04-flow-builder.jpg) | ![Rich UI Payment Checkout](screenshots/public-chat-rich-ui.png) |

---

## 7. Omnichannel & Live Inbox
- **Web Chat:** Mark one agent as **Public Customer-Facing Agent** and share `/chat/{public_slug}` (`:5174`).
- **WhatsApp:** Configure Meta `Phone Number ID`, `WABA ID`, and `Access Token` in **3. Channels & Inbox → WhatsApp**.
- **Voice / LiveKit:** Configure LiveKit/SIP + STT/TTS in **3. Channels & Inbox → Voice & LiveKit**.
- **Live Inbox:** Monitor live chats, inspect **Why This Reply?** (RAG sources + Execution Timeline), and click **Takeover** to reply as a human operator.
