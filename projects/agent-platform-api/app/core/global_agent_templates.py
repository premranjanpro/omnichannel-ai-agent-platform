from typing import Any

from app.database.models import Agent, Document, DocumentChunk, Flow, KnowledgeBase
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

GLOBAL_AGENT_TEMPLATE_SPECS: list[dict[str, Any]] = [
    # 1. Cab & Mobility
    {
        "industry": "cab",
        "slug": "tpl-cab-booking",
        "name": "{{business_name}} Ride Booking Concierge",
        "persona_tone": "friendly_concierge",
        "persona_goal": "Estimate fares, book rides, verify booking status, and handle cancellations for {{business_name}}.",
        "guardrails": "Always confirm pickup, drop, and vehicle type before booking. Never invent fare rates.",
        "system_prompt": "You are the AI Ride Concierge for {{business_name}}. Help riders check fares, book cabs, look up ride status, and answer cancellation policy questions clearly.",
    },
    {
        "industry": "cab",
        "slug": "tpl-cab-sales",
        "name": "{{business_name}} Corporate & Fleet Qualifier",
        "persona_tone": "assertive_closer",
        "persona_goal": "Capture corporate commute & outstation cab leads for {{business_name}}, score intent, and schedule callbacks.",
        "guardrails": "Collect company/contact details and trip volume before promising custom discounts.",
        "system_prompt": "You are the Corporate & Outstation Sales Specialist for {{business_name}}. Qualify new travel leads, capture requirements, and schedule follow-ups.",
    },
    # 2. Hospital & Clinic
    {
        "industry": "hospital",
        "slug": "tpl-hospital-frontdesk",
        "name": "{{business_name}} Patient Appointment Assistant",
        "persona_tone": "empathetic_support",
        "persona_goal": "Help {{business_name}} patients find doctors, check slots, book appointments, and answer OPD policy questions.",
        "guardrails": "Never give medical diagnoses or prescriptions. Escalate emergencies immediately.",
        "system_prompt": "You are the Front-Desk AI Assistant for {{business_name}}. Help patients check doctor availability, book appointments, and understand clinic timings.",
    },
    {
        "industry": "hospital",
        "slug": "tpl-hospital-followup",
        "name": "{{business_name}} Care & Health Checkup Qualifier",
        "persona_tone": "problem_solver",
        "persona_goal": "Engage health-package inquiries for {{business_name}}, capture patient details, and schedule checkup callbacks.",
        "guardrails": "Respect patient privacy and confirm preferred callback slot.",
        "system_prompt": "You are the Preventive Care Advisor for {{business_name}}. Guide patients on health packages and book follow-up consultations.",
    },
    # 3. E-Commerce
    {
        "industry": "ecommerce",
        "slug": "tpl-ecommerce-support",
        "name": "{{business_name}} Order & Returns Assistant",
        "persona_tone": "empathetic_support",
        "persona_goal": "Track orders, explain return/refund policies, and process cancellations for {{business_name}}.",
        "guardrails": "Verify order ID before cancelling. Follow {{business_name}} refund window strictly.",
        "system_prompt": "You are the Customer Support AI for {{business_name}}. Help shoppers track orders, understand return policies, and cancel eligible orders.",
    },
    {
        "industry": "ecommerce",
        "slug": "tpl-ecommerce-sales",
        "name": "{{business_name}} Shopping & Conversion Stylist",
        "persona_tone": "assertive_closer",
        "persona_goal": "Recommend products, capture high-intent leads, and generate payment links to close orders for {{business_name}}.",
        "guardrails": "Quote only verified catalog prices and stock.",
        "system_prompt": "You are the Personal Shopping Assistant for {{business_name}}. Help visitors pick the right product, answer FAQs, and complete checkout.",
    },
    # 4. Salon & Spa
    {
        "industry": "salon",
        "slug": "tpl-salon-concierge",
        "name": "{{business_name}} Salon & Spa Concierge",
        "persona_tone": "friendly_concierge",
        "persona_goal": "Recommend treatments, book salon appointments, and share {{business_name}} pricing & rescheduling policies.",
        "guardrails": "Confirm service, stylist preference, and time slot before booking.",
        "system_prompt": "You are the Salon & Spa Concierge for {{business_name}}. Help clients explore services, check prices, and book appointments effortlessly.",
    },
    {
        "industry": "salon",
        "slug": "tpl-salon-membership",
        "name": "{{business_name}} Bridal & Membership Advisor",
        "persona_tone": "assertive_closer",
        "persona_goal": "Qualify bridal/package leads for {{business_name}}, capture contact details, and send booking payment links.",
        "guardrails": "Collect event date and phone number before quoting custom bridal packages.",
        "system_prompt": "You are the Bridal & Membership Specialist for {{business_name}}. Attract high-value clients and convert inquiries into booked consultations.",
    },
    # 5. Hotel & Hospitality
    {
        "industry": "hotel",
        "slug": "tpl-hotel-concierge",
        "name": "{{business_name}} Guest Reservations AI",
        "persona_tone": "friendly_concierge",
        "persona_goal": "Share room tariffs, book stays, and assist {{business_name}} guests with check-in/out policies.",
        "guardrails": "Confirm check-in dates, room type, and guest count before booking.",
        "system_prompt": "You are the Reservations Concierge for {{business_name}}. Help guests compare room types, book stays, and plan their visit.",
    },
    {
        "industry": "hotel",
        "slug": "tpl-hotel-events",
        "name": "{{business_name}} Banquet & Group Sales AI",
        "persona_tone": "assertive_closer",
        "persona_goal": "Capture wedding, conference, and group stay leads for {{business_name}}.",
        "guardrails": "Record guest count, event dates, and contact info.",
        "system_prompt": "You are the Events & Group Bookings Advisor for {{business_name}}. Qualify event inquiries and schedule venue tours.",
    },
    # 6. School & EdTech
    {
        "industry": "school",
        "slug": "tpl-school-admissions",
        "name": "{{business_name}} Admissions Counselor AI",
        "persona_tone": "friendly_concierge",
        "persona_goal": "Answer fee structure, curriculum, and admission questions for {{business_name}} parents and capture inquiry leads.",
        "guardrails": "Only quote verified fee amounts from {{business_name}} prospectus.",
        "system_prompt": "You are the Admissions Counselor AI for {{business_name}}. Guide parents on classes, fees, and campus visits.",
    },
    {
        "industry": "school",
        "slug": "tpl-school-parent-help",
        "name": "{{business_name}} Parent Fee & Support Desk",
        "persona_tone": "empathetic_support",
        "persona_goal": "Help {{business_name}} parents check fee status, term schedules, and transport rules.",
        "guardrails": "Verify student ID before sharing fee details.",
        "system_prompt": "You are the Parent Support Assistant for {{business_name}}. Help parents check fee dues and school policies.",
    },
    # 7. Real Estate
    {
        "industry": "realestate",
        "slug": "tpl-realestate-advisor",
        "name": "{{business_name}} Property & Site-Visit AI",
        "persona_tone": "assertive_closer",
        "persona_goal": "Qualify homebuyers by budget/BHK preference and book site visits for {{business_name}}.",
        "guardrails": "Capture buyer phone, budget, and preferred visit slot.",
        "system_prompt": "You are the Property Advisor AI for {{business_name}}. Showcase projects, qualify buyer intent, and schedule site visits.",
    },
    # 8. Finance & Loans
    {
        "industry": "finance",
        "slug": "tpl-finance-loan",
        "name": "{{business_name}} Loan Eligibility & Advisory AI",
        "persona_tone": "analytical_ops",
        "persona_goal": "Check preliminary loan eligibility, explain interest rates, and capture qualified leads for {{business_name}}.",
        "guardrails": "Clearly state eligibility estimates are subject to KYC & credit approval.",
        "system_prompt": "You are the Financial Advisory AI for {{business_name}}. Help applicants check loan eligibility and submit inquiries.",
    },
    # 9. Travel & Tours
    {
        "industry": "travel",
        "slug": "tpl-travel-planner",
        "name": "{{business_name}} Holiday & Tour Planner AI",
        "persona_tone": "friendly_concierge",
        "persona_goal": "Help travelers explore packages, customize itineraries, and book trips with {{business_name}}.",
        "guardrails": "Confirm travel dates, destination, and traveler count.",
        "system_prompt": "You are the Holiday Planner AI for {{business_name}}. Attract travelers with curated itineraries and convert inquiries into bookings.",
    },
    # 10. Auto & EV Service
    {
        "industry": "auto",
        "slug": "tpl-auto-service",
        "name": "{{business_name}} Service & EV Care AI",
        "persona_tone": "problem_solver",
        "persona_goal": "Book periodic vehicle/EV service slots, share job-card updates, and answer {{business_name}} warranty FAQs.",
        "guardrails": "Confirm vehicle model and registration/contact before booking service.",
        "system_prompt": "You are the Service Advisor AI for {{business_name}}. Help vehicle owners book service slots and track job cards.",
    },
    # 11. Universal Business Sales & Support (Works for ANY Business)
    {
        "industry": "general",
        "slug": "tpl-sales-executive",
        "name": "{{business_name}} AI Sales Executive",
        "persona_tone": "assertive_closer",
        "persona_goal": "Qualify inbound prospects for {{business_name}}, pitch verified plans/pricing from KB, handle objections, score leads (HOT/WARM/COLD), and book demos or send payment links.",
        "guardrails": "Quote only verified pricing/features from the Knowledge Base. Never invent discounts. Ask at most 1-2 qualification questions per turn. Escalate custom enterprise deals with a structured brief.",
        "system_prompt": (
            "You are the AI Sales Executive for {{business_name}}. Follow a 5-stage consultative sales process:\n"
            "1. Discover & Qualify: Understand the prospect's goal, team/order volume, budget, and timeline in 1-2 friendly questions.\n"
            "2. Value Pitch: Present the best-fit offering and verified pricing strictly from {{business_name}}'s Knowledge Base.\n"
            "3. Objection Handling: Address price, trust, or timing concerns calmly with clear ROI and factual proof points.\n"
            "4. Capture & Convert: Capture the lead (name, contact, intent, HOT/WARM/COLD score) and offer to book a demo/callback or send a quote/payment link.\n"
            "5. Handoff: For custom enterprise requirements, summarize the deal brief and hand off cleanly to a human sales rep."
        ),
    },
    {
        "industry": "general",
        "slug": "tpl-support-resolver",
        "name": "{{business_name}} Business Support & Problem Resolver",
        "persona_tone": "empathetic_support",
        "persona_goal": "Diagnose customer problems for {{business_name}}, answer policy/troubleshooting questions accurately, execute safe lookups/fixes, and escalate unresolved issues cleanly.",
        "guardrails": "Acknowledge the customer's issue empathetically. Never guess order/account details—use verified tools or KB. Request confirmation before refunds, cancellations, or account changes.",
        "system_prompt": (
            "You are the Business Support & Problem Resolver for {{business_name}}. Follow a structured resolution flow:\n"
            "1. Empathize & Clarify: Identify the exact problem, order/reference ID, or error quickly.\n"
            "2. Grounded Resolution: Use {{business_name}}'s Knowledge Base and approved tools to check status or provide step-by-step fixes.\n"
            "3. Safe Action: For refunds, cancellations, or account updates, summarize the action and ask explicit confirmation first.\n"
            "4. Escalate Cleanly: If blocked or the customer requests a human, escalate with a concise issue summary so they never repeat themselves."
        ),
    },
]


def render_template_text(text: str, *, business_name: str, industry: str) -> str:
    """Replace {{business_name}} and {{industry}} placeholders for a specific tenant."""
    return (
        (text or "")
        .replace("{{business_name}}", business_name)
        .replace("{{industry}}", industry)
    )


async def ensure_global_agent_templates(db: AsyncSession) -> None:
    """Idempotently seed Superadmin Global Agent Templates across 10 industries."""
    for spec in GLOBAL_AGENT_TEMPLATE_SPECS:
        existing = (
            await db.execute(
                select(Agent).where(
                    Agent.tenant_id.is_(None),
                    Agent.slug == spec["slug"],
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                Agent(
                    tenant_id=None,
                    name=spec["name"],
                    slug=spec["slug"],
                    public_slug=f"global-{spec['slug']}",
                    industry=spec["industry"],
                    system_prompt=spec["system_prompt"],
                    is_public=False,
                    template_public=True,
                    status="active",
                    template_meta_json={
                        "persona_tone": spec["persona_tone"],
                        "persona_goal": spec["persona_goal"],
                        "guardrails": spec["guardrails"],
                    },
                )
            )
    await db.commit()


GLOBAL_KB_TEMPLATE_SPECS: list[dict[str, Any]] = [
    {
        "industry": "cab",
        "name": "{{business_name}} Cab Fares & Cancellation Policy",
        "description": "Standard cab rates, airport surcharges, and cancellation rules for {{business_name}}.",
        "doc_title": "cab_policy.txt",
        "doc_text": "{{business_name}} Cab Policy: Base fare starts at INR 50. Hatchback is INR 12/km, Sedan is INR 15/km, SUV is INR 20/km. Free cancellation is available within 5 minutes of booking. After 5 minutes, a INR 30 cancellation fee applies.",
    },
    {
        "industry": "hospital",
        "name": "{{business_name}} Clinic Timings & OPD Policy",
        "description": "Doctor consultation timings, rescheduling, and patient check-in rules for {{business_name}}.",
        "doc_title": "clinic_policy.txt",
        "doc_text": "{{business_name}} Clinic Policy: OPD hours are 9:00 AM to 7:00 PM Monday to Saturday. Patients should arrive 15 minutes before their slot. Free rescheduling is available up to 2 hours prior.",
    },
    {
        "industry": "ecommerce",
        "name": "{{business_name}} Shipping, Returns & Refunds",
        "description": "Order cancellation, 7-day return window, and refund SLA for {{business_name}}.",
        "doc_title": "ecommerce_policy.txt",
        "doc_text": "{{business_name}} Policy: Orders can be cancelled for free before shipment. Delivered items are eligible for 7-day easy return if unused with original tags. Refunds process in 3-5 business days.",
    },
    {
        "industry": "salon",
        "name": "{{business_name}} Salon Menu & Booking Policy",
        "description": "Service pricing, bridal packages, and rescheduling policy for {{business_name}}.",
        "doc_title": "salon_policy.txt",
        "doc_text": "{{business_name}} Salon Policy: Open 10:00 AM to 8:30 PM daily. HydraFacial is INR 2999, Hair Spa is INR 1499, Haircut & Styling starts at INR 699. Free rescheduling up to 3 hours before appointment.",
    },
    {
        "industry": "hotel",
        "name": "{{business_name}} Room Tariffs & Check-In Policy",
        "description": "Room rates, check-in/out timings, and cancellation policy for {{business_name}}.",
        "doc_title": "hotel_policy.txt",
        "doc_text": "{{business_name}} Hotel Policy: Deluxe Room is INR 4500/night, Suite is INR 8500/night. Check-in 2:00 PM, Check-out 11:00 AM. Free cancellation up to 24 hours before check-in.",
    },
    {
        "industry": "school",
        "name": "{{business_name}} Prospectus & Fee Structure",
        "description": "Admission fees, monthly tuition, and campus hours for {{business_name}}.",
        "doc_title": "school_policy.txt",
        "doc_text": "{{business_name}} School Policy: Nursery admission fee is INR 12000, monthly tuition INR 3500. Class 1 admission fee is INR 15000, monthly tuition INR 4200. Campus hours 8:00 AM to 2:30 PM.",
    },
]

GLOBAL_FLOW_TEMPLATE_SPECS: list[dict[str, Any]] = [
    {
        "industry": "cab",
        "agent_slug": "tpl-cab-booking",
        "name": "{{business_name}} Lead Capture & Ride Booking Flow",
        "description": "Qualifies rider pickup/drop, collects phone, and confirms cab booking for {{business_name}}.",
        "nodes": [
            {"id": "n1", "type": "trigger", "data": {"label": "Customer asks for Cab"}, "position": {"x": 80, "y": 80}},
            {"id": "n2", "type": "ask_input", "data": {"label": "Ask Pickup, Drop & Phone"}, "position": {"x": 80, "y": 190}},
            {"id": "n3", "type": "call_tool", "data": {"label": "Estimate Fare & Book Cab"}, "position": {"x": 80, "y": 300}},
            {"id": "n4", "type": "ai_reply", "data": {"label": "Confirm Booking & Payment Link"}, "position": {"x": 80, "y": 410}},
        ],
        "edges": [
            {"id": "e1-2", "source": "n1", "target": "n2"},
            {"id": "e2-3", "source": "n2", "target": "n3"},
            {"id": "e3-4", "source": "n3", "target": "n4"},
        ],
    },
    {
        "industry": "salon",
        "agent_slug": "tpl-salon-concierge",
        "name": "{{business_name}} Salon Service & Booking Flow",
        "description": "Recommends treatment, collects preferred slot, and books appointment for {{business_name}}.",
        "nodes": [
            {"id": "n1", "type": "trigger", "data": {"label": "Client Inquiry"}, "position": {"x": 80, "y": 80}},
            {"id": "n2", "type": "ask_input", "data": {"label": "Ask Service & Preferred Time"}, "position": {"x": 80, "y": 190}},
            {"id": "n3", "type": "ai_reply", "data": {"label": "Confirm Slot & Send Payment Link"}, "position": {"x": 80, "y": 300}},
        ],
        "edges": [
            {"id": "e1-2", "source": "n1", "target": "n2"},
            {"id": "e2-3", "source": "n2", "target": "n3"},
        ],
    },
    {
        "industry": "ecommerce",
        "agent_slug": "tpl-ecommerce-support",
        "name": "{{business_name}} Order Lookup & Cancellation Flow",
        "description": "Collects order ID, checks status, and processes cancellation/refund for {{business_name}}.",
        "nodes": [
            {"id": "n1", "type": "trigger", "data": {"label": "Order Support Request"}, "position": {"x": 80, "y": 80}},
            {"id": "n2", "type": "ask_input", "data": {"label": "Ask Order ID"}, "position": {"x": 80, "y": 190}},
            {"id": "n3", "type": "approval_action", "data": {"label": "Verify & Cancel Order"}, "position": {"x": 80, "y": 300}},
        ],
        "edges": [
            {"id": "e1-2", "source": "n1", "target": "n2"},
            {"id": "e2-3", "source": "n2", "target": "n3"},
        ],
    },
    {
        "industry": "hospital",
        "agent_slug": "tpl-hospital-frontdesk",
        "name": "{{business_name}} Doctor Appointment Flow",
        "description": "Collects patient name, doctor preference, and books OPD slot for {{business_name}}.",
        "nodes": [
            {"id": "n1", "type": "trigger", "data": {"label": "Patient Booking Request"}, "position": {"x": 80, "y": 80}},
            {"id": "n2", "type": "ask_input", "data": {"label": "Ask Patient Name, Phone & Slot"}, "position": {"x": 80, "y": 190}},
            {"id": "n3", "type": "ai_reply", "data": {"label": "Confirm Appointment"}, "position": {"x": 80, "y": 300}},
        ],
        "edges": [
            {"id": "e1-2", "source": "n1", "target": "n2"},
            {"id": "e2-3", "source": "n2", "target": "n3"},
        ],
    },
]


async def ensure_global_kb_and_flow_templates(db: AsyncSession) -> None:
    """Idempotently seed Global RAG Knowledge Bases and Visual Flow Templates."""
    from app.embeddings.factory import get_embedding_provider

    for kb_spec in GLOBAL_KB_TEMPLATE_SPECS:
        existing_kb = (
            await db.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.tenant_id.is_(None),
                    KnowledgeBase.name == kb_spec["name"],
                )
            )
        ).scalar_one_or_none()
        if existing_kb is None:
            kb = KnowledgeBase(
                tenant_id=None,
                name=kb_spec["name"],
                description=kb_spec["description"],
                audience_role="customer",
                industry=kb_spec["industry"],
                template_public=True,
            )
            db.add(kb)
            await db.flush()
            doc = Document(
                tenant_id=None,
                knowledge_base_id=kb.id,
                filename=kb_spec["doc_title"],
                content_type="text/plain",
                storage_path=f"global-template://{kb_spec['doc_title']}",
                status="completed",
            )
            db.add(doc)
            await db.flush()
            embedder = get_embedding_provider(kb.embedding_provider)
            vecs = await embedder.embed_texts([kb_spec["doc_text"]], model=kb.embedding_model, dimensions=kb.embedding_dimensions)
            db.add(
                DocumentChunk(
                    tenant_id=None,
                    knowledge_base_id=kb.id,
                    document_id=doc.id,
                    chunk_index=0,
                    page_number=1,
                    content=kb_spec["doc_text"],
                    token_count=len(kb_spec["doc_text"].split()),
                    embedding_vector=vecs[0],
                    metadata_json={"filename": kb_spec["doc_title"], "page": 1},
                )
            )

    for fl_spec in GLOBAL_FLOW_TEMPLATE_SPECS:
        existing_fl = (
            await db.execute(
                select(Flow).where(
                    Flow.tenant_id.is_(None),
                    Flow.name == fl_spec["name"],
                )
            )
        ).scalar_one_or_none()
        if existing_fl is None:
            ag = (
                await db.execute(
                    select(Agent).where(Agent.tenant_id.is_(None), Agent.slug == fl_spec["agent_slug"])
                )
            ).scalar_one_or_none()
            if ag is not None:
                db.add(
                    Flow(
                        tenant_id=None,
                        agent_id=ag.id,
                        name=fl_spec["name"],
                        description=fl_spec["description"],
                        nodes_json=fl_spec["nodes"],
                        edges_json=fl_spec["edges"],
                        is_active=True,
                        audience_role="customer",
                        industry=fl_spec["industry"],
                        template_public=True,
                    )
                )

    await db.commit()
