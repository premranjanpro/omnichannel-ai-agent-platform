from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    CustomerProfile,
    Document,
    Flow,
    IngestionJob,
    KnowledgeBase,
    Tenant,
    TenantMembership,
    TenantRole,
    User,
    WalletAccount,
)
from app.rag.ingestion import run_ingestion_job
from app.tenants.router import DEFAULT_ROLE_MENUS

INDUSTRY_TENANT_SPECS = [
    {
        "key": "cab",
        "owner_email": "prem.cab@gindiahr.com",
        "tenant_name": "Metro Cabs India",
        "tenant_slug": "metro-cabs",
        "brand_color": "#f59e0b",
        "agent_name": "Metro Cab AI",
        "agent_slug": "cab-bot",
        "roles": [
            ("customer", "Passenger / Rider", "Books rides, checks fares & wallet"),
            ("driver", "Driver Partner", "Checks weekly payouts, incentives & trip rules"),
            ("vendor", "Fleet Vendor", "Manages multi-car fleet settlements"),
            ("corporate", "Corporate Client", "Employee commute billing & GST invoices"),
        ],
        "rag_groups": [
            ("Customer Ride FAQ", "customer", "customer_cab_faq.txt", "Metro Cabs minimum fare is INR 49. Free cancellation within 3 minutes of booking."),
            ("Driver Payout Policy", "driver", "driver_payout_policy.txt", "Driver weekly payouts settle every Tuesday. Peak hour bonus is +20% between 8 AM and 11 AM."),
            ("Vendor & Corporate SOP", "corporate", "corporate_cab_sop.txt", "Corporate clients receive consolidated monthly GST invoices on the 5th of every month."),
        ],
        "flows": [
            ("Customer Ride Booking Flow", "customer"),
            ("Driver Payout & Support Flow", "driver"),
        ],
        "customers": [
            ("Aarav Rider", "+919811100001", "aarav.rider@example.com", "customer", "Prefers Sedan cabs for airport drops.", 50000),
            ("Raju Driver", "+919811100002", "raju.driver@example.com", "driver", "Top rated driver, Maruti Dzire DL01AB1234.", 125000),
            ("Vikram Fleet", "+919811100003", "vikram.fleet@example.com", "vendor", "Owns 12 cabs in Delhi NCR.", 350000),
        ],
    },
    {
        "key": "hotel",
        "owner_email": "prem.hotel@gindiahr.com",
        "tenant_name": "Royal Heritage Hotels",
        "tenant_slug": "royal-hotel",
        "brand_color": "#0ea5e9",
        "agent_name": "Royal Concierge AI",
        "agent_slug": "hotel-bot",
        "roles": [
            ("guest", "Hotel Guest", "Room booking, check-in, room service & spa"),
            ("corporate", "Corporate Booker", "Conference halls & bulk room blocks"),
            ("travel_agent", "Travel Partner", "B2B agent commission & vouchers"),
            ("housekeeping", "Housekeeping Staff", "Room readiness & maintenance tickets"),
        ],
        "rag_groups": [
            ("Guest Check-In & Amenities", "guest", "guest_hotel_guide.txt", "Standard check-in is 2:00 PM and check-out is 11:00 AM. Complimentary breakfast is served 7:30 AM to 10:30 AM."),
            ("Corporate & Travel Agent Rates", "corporate", "hotel_b2b_rates.txt", "Corporate bookings of 10+ rooms get 25% discount and free conference projector."),
        ],
        "flows": [
            ("Guest Room Reservation Flow", "guest"),
            ("Corporate Event Inquiry Flow", "corporate"),
        ],
        "customers": [
            ("Meera Kapoor", "+919822200001", "meera.guest@example.com", "guest", "Prefers high-floor quiet sea-view room.", 80000),
            ("Taj Travels B2B", "+919822200002", "b2b@tajtravels.com", "travel_agent", "15% partner commission tier.", 200000),
        ],
    },
    {
        "key": "hospital",
        "owner_email": "prem.hospital@gindiahr.com",
        "tenant_name": "Apex Care Hospital",
        "tenant_slug": "apex-hospital",
        "brand_color": "#10b981",
        "agent_name": "Apex Care Assistant",
        "agent_slug": "hospital-bot",
        "roles": [
            ("patient", "Patient", "OPD appointments, lab reports & billing"),
            ("doctor", "Doctor", "OPD schedule & patient triage notes"),
            ("staff", "Nursing / Staff", "Ward allocation & pharmacy stock"),
        ],
        "rag_groups": [
            ("Patient OPD & Insurance FAQ", "patient", "patient_opd_faq.txt", "OPD hours are 9:00 AM to 7:00 PM Monday to Saturday. Cashless TPA insurance is accepted for all major providers."),
            ("Doctor & Staff Protocol", "doctor", "doctor_opd_sop.txt", "Emergency triage cases must be escalated to ICU duty officer within 3 minutes."),
        ],
        "flows": [
            ("Patient OPD Appointment Flow", "patient"),
            ("Doctor Schedule & Lab Flow", "doctor"),
        ],
        "customers": [
            ("Suresh Verma", "+919833300001", "suresh.patient@example.com", "patient", "Prefers morning cardiology slots.", 40000),
            ("Dr. Ananya Rao", "+919833300002", "ananya.dr@apexcare.com", "doctor", "Senior Cardiologist, OPD Room 204.", 0),
        ],
    },
    {
        "key": "school",
        "owner_email": "prem.school@gindiahr.com",
        "tenant_name": "Sunrise Public School",
        "tenant_slug": "sunrise-school",
        "brand_color": "#8b5cf6",
        "agent_name": "Sunrise Counselor AI",
        "agent_slug": "school-bot",
        "roles": [
            ("student", "Student", "Timetable, exam dates & library rules"),
            ("parent", "Parent / Guardian", "Admission fees, bus routes & attendance"),
            ("teacher", "Faculty / Teacher", "Leave requests & grade submission"),
        ],
        "rag_groups": [
            ("Parent Admission & Fee Prospectus", "parent", "school_prospectus.txt", "Class 1 to 5 annual fee is INR 32,000. Optional school bus transport is INR 2,200 per month."),
            ("Student Exam & Library Rules", "student", "student_handbook.txt", "Annual exams start March 10. Library books are issued for 14 days."),
        ],
        "flows": [
            ("Parent Admission & Fee Flow", "parent"),
            ("Student Exam Helpdesk Flow", "student"),
        ],
        "customers": [
            ("Priya Nair (Parent)", "+919844400001", "priya.parent@example.com", "parent", "Parent of Class 3 student Kabir.", 32000),
            ("Kabir Nair", "+919844400002", "kabir.student@example.com", "student", "Class 3 Section B.", 0),
        ],
    },
    {
        "key": "shop",
        "owner_email": "prem.shop@gindiahr.com",
        "tenant_name": "BharatMart E-Commerce",
        "tenant_slug": "bharatmart-shop",
        "brand_color": "#ec4899",
        "agent_name": "BharatMart Shop AI",
        "agent_slug": "shop-bot",
        "roles": [
            ("customer", "Shopper", "Order tracking, returns, refunds & wallet"),
            ("vendor", "Seller / Merchant", "Inventory sync, payouts & commission"),
            ("driver", "Delivery Partner", "COD settlement & delivery routes"),
        ],
        "rag_groups": [
            ("Customer Return & Refund Policy", "customer", "shop_returns.txt", "7-day hassle-free return on all apparel and electronics. Instant wallet refund on pickup."),
            ("Seller Payout & Commission Guide", "vendor", "seller_payouts.txt", "Seller settlements happen T+3 days after delivery with 8% marketplace fee."),
        ],
        "flows": [
            ("Customer Order & Refund Flow", "customer"),
            ("Seller Payout & Catalog Flow", "vendor"),
        ],
        "customers": [
            ("Neha Gupta", "+919855500001", "neha.shop@example.com", "customer", "Prime shopper, prefers UPI/wallet refunds.", 75000),
            ("Karan Electronics", "+919855500002", "karan.seller@example.com", "vendor", "Verified electronics seller.", 450000),
        ],
    },
]


def _default_flow_graph(title: str, role: str) -> tuple[list[dict], list[dict]]:
    nodes = [
        {"id": "1", "type": "input", "position": {"x": 80, "y": 40}, "data": {"label": f"Start ({role})"}},
        {"id": "2", "position": {"x": 80, "y": 140}, "data": {"label": f"RAG Lookup ({role} KB)"}},
        {"id": "3", "type": "output", "position": {"x": 80, "y": 240}, "data": {"label": f"Reply / Action ({title})"}},
    ]
    edges = [
        {"id": "e1-2", "source": "1", "target": "2"},
        {"id": "e2-3", "source": "2", "target": "3"},
    ]
    return nodes, edges


async def ensure_5_industry_tenants(session: AsyncSession) -> None:
    """Idempotently seed all 5 industry tenants, 5 staff users each, roles, RAG docs, flows & customers."""
    common_pw_hash = hash_password("12345678")

    for spec in INDUSTRY_TENANT_SPECS:
        t_slug = str(spec["tenant_slug"])
        tenant = (await session.execute(select(Tenant).where(Tenant.slug == t_slug))).scalar_one_or_none()
        if tenant is not None:
            continue

        tenant = Tenant(
            name=str(spec["tenant_name"]),
            slug=t_slug,
            status="active",
            plan="pro",
            brand_color=str(spec["brand_color"]),
        )
        session.add(tenant)
        await session.flush()

        # 1. Seed 5 Staff Users (owner, admin, manager, operator, viewer)
        key = str(spec["key"])
        staff_defs = [
            (str(spec["owner_email"]), f"Prem ({key.title()} Owner)", "owner"),
            (f"admin.{key}@gindiahr.com", f"Admin ({key.title()})", "admin"),
            (f"manager.{key}@gindiahr.com", f"Manager ({key.title()})", "manager"),
            (f"operator.{key}@gindiahr.com", f"Operator ({key.title()})", "operator"),
            (f"viewer.{key}@gindiahr.com", f"Viewer ({key.title()})", "viewer"),
        ]
        for email, full_name, role_name in staff_defs:
            u = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if u is None:
                u = User(
                    email=email,
                    password_hash=common_pw_hash,
                    full_name=full_name,
                    is_active=True,
                    is_superadmin=False,
                    email_verified=True,
                )
                session.add(u)
                await session.flush()
            session.add(
                TenantMembership(
                    tenant_id=tenant.id,
                    user_id=u.id,
                    role=role_name,
                    allowed_menus_json=DEFAULT_ROLE_MENUS[role_name],
                )
            )

        # 2. Seed Public AI Agent
        agent = Agent(
            tenant_id=tenant.id,
            name=str(spec["agent_name"]),
            slug=str(spec["agent_slug"]),
            public_slug=str(spec["agent_slug"]),
            industry=key,
            system_prompt=f"You are {spec['agent_name']} for {spec['tenant_name']}. Help each user role accurately.",
            is_public=True,
            status="active",
        )
        session.add(agent)
        await session.flush()

        # 3. Seed Industry Roles
        for r_key, r_name, r_desc in spec["roles"]:
            session.add(
                TenantRole(
                    tenant_id=tenant.id,
                    role_key=r_key,
                    display_name=r_name,
                    industry=key,
                    description=r_desc,
                )
            )

        # 4. Seed Role-Scoped RAG Knowledge Groups + Ingest Real Documents
        for kb_name, kb_role, doc_name, doc_text in spec["rag_groups"]:
            kb = KnowledgeBase(
                tenant_id=tenant.id,
                name=kb_name,
                audience_role=kb_role,
                embedding_provider="mock",
                embedding_model="text-embedding-3-small",
                embedding_dimensions=128,
            )
            session.add(kb)
            await session.flush()
            session.add(AgentKnowledgeBase(tenant_id=tenant.id, agent_id=agent.id, knowledge_base_id=kb.id))

            doc = Document(
                tenant_id=tenant.id,
                knowledge_base_id=kb.id,
                filename=doc_name,
                content_type="text/plain",
                storage_path=f"seed://{t_slug}/{doc_name}",
                status="pending",
            )
            session.add(doc)
            await session.flush()
            job = IngestionJob(
                tenant_id=tenant.id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                status="queued",
            )
            session.add(job)
            await session.flush()
            await run_ingestion_job(session, job_id=job.id, file_bytes=doc_text.encode("utf-8"))

        # 5. Seed Role-Scoped Flows
        for flow_name, flow_role in spec["flows"]:
            nodes, edges = _default_flow_graph(flow_name, flow_role)
            session.add(
                Flow(
                    tenant_id=tenant.id,
                    agent_id=agent.id,
                    name=flow_name,
                    description=f"Automated {flow_role} workflow for {spec['tenant_name']}",
                    nodes_json=nodes,
                    edges_json=edges,
                    audience_role=flow_role,
                    is_active=True,
                )
            )

        # 6. Seed Sample Customers + Wallets
        for c_name, c_phone, c_email, c_role, c_mem, c_bal in spec["customers"]:
            session.add(
                CustomerProfile(
                    tenant_id=tenant.id,
                    external_user_id=c_phone,
                    audience_role=c_role,
                    channel="web_public",
                    display_name=c_name,
                    phone=c_phone,
                    email=c_email,
                    long_memory_summary=c_mem,
                )
            )
            if c_bal > 0:
                session.add(
                    WalletAccount(
                        tenant_id=tenant.id,
                        owner_type="customer",
                        owner_id=c_phone,
                        currency="INR",
                        balance_minor=c_bal,
                    )
                )

        await session.commit()
