import { useState } from 'react';

interface HelpSection {
  id: string;
  title: string;
  badge: string;
  summary: string;
  targetPage?: string;
  ctaLabel?: string;
  steps: string[];
  details?: { name: string; fields: string; effect: string }[];
}

const HELP_SECTIONS: HelpSection[] = [
  {
    id: 'quickstart',
    title: '1. 5-Minute Quick Start (New Business Setup)',
    badge: 'Start Here',
    summary: 'Go from a brand-new workspace to a live AI agent answering customers and booking orders.',
    targetPage: 'dashboard',
    ctaLabel: 'Open Dashboard',
    steps: [
      'After signing up, click "Setup Business Wizard" at the top of the screen.',
      'Fill in your Business Name, Industry (Cab, Hospital, E-Commerce, Salon, Hotel, School), Timezone, and Language.',
      'Click any 1-Click Industry Template (e.g., "Switch to Salon" or "Apply Cab Template"). This automatically creates your starter Public Agent, Policy Knowledge Base, and Customer Roles.',
      'Your agents automatically inherit the Superadmin default Public AI Model (Gemini / Groq / OpenRouter) so you can chat immediately with zero model setup.',
      'To switch industries later (e.g., E-Commerce to Salon), click "Business: <industry> • Switch Industry / Template" at the top of your workspace.',
    ],
  },
  {
    id: 'models',
    title: '2. AI Models (Platform Default vs Your Own Key)',
    badge: 'LLM Brain',
    summary: 'Understand how AI models power your agents and how to add your own API key (BYOK).',
    targetPage: 'models',
    ctaLabel: 'Open AI Models',
    steps: [
      'Open "2. Agents & Flows -> AI Models". You will see all Public+Active platform models (such as Google Gemini 2.5 Flash, Groq, OpenRouter) ready to use.',
      'To use your own API key (OpenAI, Groq, Gemini, Anthropic, OpenRouter, or Local Ollama/vLLM), click "+ Add AI Model", choose your provider, paste your key, and save.',
      'Click "Set Active Default" on any model to bind it across all agents in your workspace.',
      'You can Activate or Deactivate your own BYOK models anytime using the Active/Inactive toggle.',
      'Error transparency: If a Global platform key has an issue, customers see a safe fallback message. If your own BYOK key has a quota or auth error, the exact provider error is shown so you can fix it immediately.',
    ],
  },
  {
    id: 'rag',
    title: '3. RAG Knowledge Base (Works Even Without Any External APIs)',
    badge: 'No-API Ready',
    summary: 'Upload PDFs, DOCX, text, or website URLs so agents answer policies, pricing, and FAQs with citations.',
    targetPage: 'rag',
    ctaLabel: 'Open RAG Knowledge',
    steps: [
      'Open "1. Integrations & Data -> RAG Knowledge". You can run 100% on RAG with zero external Business APIs.',
      'Quick option: Under "Ready-Made Knowledge Base Templates (For Your Industry)", click "+ Copy & Add" to clone a pre-built policy KB into your account.',
      'Custom option: Click "+ Add RAG Group", set an Audience Role ("customer", "driver", "associate", or "all"), and upload PDF/DOCX/TXT/MD/CSV/JSON files or paste a public Website URL.',
      'For best Hindi/Hinglish and semantic accuracy, click "Upgrade to Live Embeddings" when a Gemini or OpenAI key is active.',
      'Finally, attach the Knowledge Base to your agent under "Agents & Playground -> Edit -> 3. Knowledge".',
    ],
  },
  {
    id: 'apis',
    title: '4. Connecting Business APIs (Swagger / OpenAPI) & MCP Servers',
    badge: 'Live Actions',
    summary: 'Let your AI agent check live availability, calculate fares, create bookings, and cancel orders.',
    targetPage: 'apis',
    ctaLabel: 'Open Business APIs',
    steps: [
      'Open "1. Integrations & Data -> Business APIs" and click "+ Import Swagger / OpenAPI".',
      'Paste your Swagger/OpenAPI JSON/YAML URL (or upload a spec file), preview the detected endpoints, select the ones you want, and click Import.',
      'Click "Configure Credentials" to store your API Key, Bearer Token, Basic Auth, or OAuth2 credentials (encrypted in Tenant Vault).',
      'Each endpoint is auto-tagged into a Capability Group (search, booking, lookup, cancellation, payment). You can adjust risk levels ("read", "write", "sensitive", "restricted") and require customer confirmation.',
      'Click "Test API" on each tool to run a sandbox call, and check "Integration Health" to see which endpoints are tested and passing.',
      'To connect an MCP Server (Streamable HTTP or SSE), open "1. Integrations & Data -> Plugins & MCP".',
    ],
  },
  {
    id: 'plugins',
    title: '5. Marketplace Plugins (Exact Setup & What Each Plugin Does)',
    badge: '10 Plugins',
    summary: 'Enable pre-built integrations without writing any backend code.',
    targetPage: 'plugins',
    ctaLabel: 'Open Plugins & MCP',
    steps: [
      'Open "1. Integrations & Data -> Plugins & MCP".',
      'Find the plugin you need, click Configure/Enable, and enter the exact credential fields listed below.',
      'Once enabled, the plugin tools become available in "Agents & Playground -> Edit -> 2. Capabilities".',
    ],
    details: [
      { name: 'Google Calendar (google-calendar)', fields: 'access_token, calendar_id', effect: 'Lets agents list events, check slot availability, book appointments, reschedule, and cancel calendar events.' },
      { name: 'Gmail (gmail)', fields: 'access_token, sender_email', effect: 'Lets agents search inbox emails, read threads, create email drafts, and send follow-up emails.' },
      { name: 'Razorpay Payments (razorpay-payments)', fields: 'key_id, key_secret', effect: 'Generates live /pay/{short_code} payment links and checkout cards inside customer chat.' },
      { name: 'Stripe Global Payments (stripe-payments)', fields: 'secret_key', effect: 'Creates Stripe checkout sessions for international card payments.' },
      { name: 'Twilio SMS & Alerts (twilio-sms)', fields: 'account_sid, auth_token, from_number', effect: 'Sends outbound SMS booking confirmations and lead follow-up alerts.' },
      { name: 'HubSpot CRM (hubspot-crm)', fields: 'access_token', effect: 'Automatically creates HubSpot deals when an agent qualifies a hot lead.' },
      { name: 'Zoho CRM (zoho-crm)', fields: 'oauth_token, org_id', effect: 'Upserts qualified leads and customer records into Zoho CRM.' },
      { name: 'Slack Team Alerts (slack-alerts)', fields: 'webhook_url', effect: 'Posts instant alerts to your internal Slack channel when a high-value lead or escalation occurs.' },
      { name: 'Shopify E-Commerce (shopify-store)', fields: 'shop_domain, admin_access_token', effect: 'Looks up live Shopify orders, fulfillment status, and customer order details.' },
      { name: 'Outbound Webhook Action (webhook-action)', fields: 'webhook_url', effect: 'Fires custom JSON webhooks to Zapier, n8n, Make, or your own backend.' },
    ],
  },
  {
    id: 'agents',
    title: '6. Multi-Agent Studio, Task Assignment & Test Playground',
    badge: 'Agents',
    summary: 'Create specialized agents (Public Concierge, Sales Qualifier, Support), assign tools & KBs, and test before publishing.',
    targetPage: 'agents',
    ctaLabel: 'Open Agents & Playground',
    steps: [
      'Open "2. Agents & Flows -> Agents & Playground".',
      'Under "Ready-Made Platform Agent Templates (For Your Industry)", click "+ Copy & Add to Account" to clone a pre-built persona with your business name already filled in (you cannot edit global templates directly, only your cloned copies).',
      'Click "Edit" on any of your agents to configure 5 tabs: 1. Persona (Goal & Guardrails), 2. Capabilities (restrict allowed_tool_names), 3. Knowledge (attach Knowledge Bases), 4. Models (Fast/Deep cost-saving routing), and 5. Schedule (background autonomous runs).',
      'Click "Test Chat" on the agent row to open the live Playground. Test both RAG policy questions and API tool calls, inspect citations and tool outputs, then click "Publish" (or "Rollback" to restore a previous version).',
    ],
  },
  {
    id: 'flows',
    title: '7. Visual Flow Builder & Lead-to-Payment Conversion',
    badge: 'Conversion',
    summary: 'Turn visitors into qualified leads and paid customers using Flows and built-in lifecycle tools.',
    targetPage: 'flows',
    ctaLabel: 'Open Flow Builder',
    steps: [
      'Open "2. Agents & Flows -> Flow Builder" and click "+ Copy & Add" on a Ready-Made Flow Template, or build a custom graph using trigger, ask_input, condition, call_tool, approval_action, and ai_reply nodes.',
      'Lead Discovery: Every agent automatically has capture_and_analyze_lead to record customer name, contact, budget, and AI score (hot/warm/cold).',
      'Follow-Up & Nurture: Agents use schedule_followup to queue Email/SMS/WhatsApp outreach for warm/hot leads.',
      'Payment Collection: Enable a gateway in "4. Business & Team -> Payments & Gateways", and your agent will automatically call create_dynamic_payment_link to send a clickable /pay/{short_code} checkout card in chat.',
    ],
  },
  {
    id: 'channels',
    title: '8. Omnichannel (Web Chat, WhatsApp, Voice) & Live Inbox',
    badge: 'Go Live',
    summary: 'Connect customer channels and monitor every AI reply, tool call, and human handoff.',
    targetPage: 'inbox',
    ctaLabel: 'Open Live Inbox',
    steps: [
      'Web Chat: Set your main customer agent to "Public Customer-Facing Agent" in Edit -> 1. Persona, then share its /chat/{public_slug} link (port 5174 locally) or embed widget.js on your website.',
      'WhatsApp: Open "3. Channels & Inbox -> WhatsApp", enter your Meta Phone Number ID, WABA ID, and Access Token, then copy the generated Webhook URL into Meta Developer Console.',
      'Voice / LiveKit: Open "3. Channels & Inbox -> Voice & LiveKit" to connect your LiveKit URL, SIP trunk, STT (Deepgram), and TTS (ElevenLabs) providers.',
      'Live Inbox: Open "3. Channels & Inbox -> Live Inbox" to watch real-time messages, click "Why this reply?" to inspect RAG confidence and the Execution Timeline, or click "Takeover" to reply as a human operator.',
    ],
  },
  {
    id: 'troubleshooting',
    title: '9. Troubleshooting & Common Fixes',
    badge: 'FAQ',
    summary: 'Quick answers for the most common setup issues.',
    steps: [
      'AI replies with "temporary AI model service interruption": Check "2. Agents & Flows -> AI Models" or Incident Center on the Dashboard. If using your own BYOK key, verify billing credits and key permissions.',
      'RAG returns no citations: Ensure your Knowledge Base is attached to the agent (Agents -> Edit -> 3. Knowledge), the Audience Role matches ("all" or "customer"), and uploaded documents finished processing.',
      'Swagger import blocks localhost/internal URLs: Check the "Allow Private Network" checkbox when importing local/internal Docker APIs.',
      'Agent does not call a newly imported API: Verify the tool status is "Approved" in Business APIs and that it is checked under Agents -> Edit -> 2. Capabilities (or set Capabilities to unrestricted).',
    ],
  },
];

export default function HelpCenterPage({
  onNavigate,
}: {
  onNavigate: (page: string) => void;
}) {
  const [query, setQuery] = useState('');

  const q = query.trim().toLowerCase();
  const filtered = HELP_SECTIONS.filter(
    (s) =>
      !q ||
      s.title.toLowerCase().includes(q) ||
      s.summary.toLowerCase().includes(q) ||
      s.steps.some((st) => st.toLowerCase().includes(q)) ||
      (s.details || []).some((d) => d.name.toLowerCase().includes(q) || d.effect.toLowerCase().includes(q))
  );

  return (
    <div style={{ display: 'grid', gap: 16 }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Tenant Setup &amp; Operations Help Center</h2>
          <p className="page-subtitle">
            Step-by-step guide to onboarding, RAG-only setup, Business APIs, every Marketplace Plugin, multi-agent task assignment, and Go-Live.
          </p>
        </div>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search help (e.g. Razorpay, WhatsApp, RAG, Swagger, Ollama)..."
          style={{ width: 320, maxWidth: '100%' }}
        />
      </div>

      {filtered.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
          No matching help topics for "{query}". Clear the search box to view all guides.
        </div>
      ) : (
        filtered.map((sec) => (
          <div key={sec.id} className="card" style={{ display: 'grid', gap: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <h3 style={{ margin: 0, fontSize: 16 }}>{sec.title}</h3>
                <span className="badge badge-ok">{sec.badge}</span>
              </div>
              {sec.targetPage && sec.ctaLabel && (
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ fontSize: 12, padding: '5px 12px' }}
                  onClick={() => onNavigate(sec.targetPage!)}
                >
                  {sec.ctaLabel} →
                </button>
              )}
            </div>
            <div style={{ fontSize: 13, color: '#475569' }}>{sec.summary}</div>
            <ol style={{ margin: 0, paddingLeft: 20, display: 'grid', gap: 6, fontSize: 13 }}>
              {sec.steps.map((step, idx) => (
                <li key={idx}>{step}</li>
              ))}
            </ol>
            {sec.details && sec.details.length > 0 && (
              <div style={{ marginTop: 6, overflowX: 'auto' }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Plugin</th>
                      <th>Required Credentials</th>
                      <th>What It Enables</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sec.details.map((d) => (
                      <tr key={d.name}>
                        <td><strong>{d.name}</strong></td>
                        <td><code>{d.fields}</code></td>
                        <td style={{ fontSize: 12.5 }}>{d.effect}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ))
      )}
    </div>
  );
}
