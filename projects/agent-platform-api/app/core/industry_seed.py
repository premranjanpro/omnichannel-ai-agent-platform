from app.core.security import hash_password
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AgentScheduleConfig,
    AgentTool,
    ApiConnection,
    ApiTool,
    Conversation,
    CustomerProfile,
    Document,
    Flow,
    IngestionJob,
    KnowledgeBase,
    Message,
    Tenant,
    TenantMembership,
    TenantRole,
    User,
    WalletAccount,
)
from app.rag.ingestion import run_ingestion_job
from app.tenants.router import DEFAULT_ROLE_MENUS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
    {
        "key": "realestate",
        "owner_email": "prem.realestate@gindiahr.com",
        "tenant_name": "Skyline Realty Group",
        "tenant_slug": "skyline-realty",
        "industry": "realestate",
        "brand_color": "#0284c7",
        "agent_name": "Puruva Property Advisor",
        "agent_slug": "puruva-realty-ai",
        "public_slug": "puruva-realty",
        "system_prompt": (
            "You are Puruva, an AI Property & Real Estate Advisor for Skyline Realty. "
            "Capture buyer/tenant leads, analyze budget & location preferences, book site visits, "
            "schedule follow-ups, and generate token booking payment links."
        ),
        "roles": [
            ("customer", "Property Buyer / Tenant", "Homebuyers and commercial tenants looking to buy or rent."),
            ("broker", "Channel Partner / Broker", "Registered real estate brokers bringing client leads."),
        ],
        "rag_groups": [
            ("Buyer Project Catalog & Pricing", "customer", "realty_projects.txt", "Skyline Heights 2BHK starts at Rs 65L, 3BHK Rs 92L. Site visits open 10 AM - 7 PM daily. Token booking Rs 25,000."),
            ("Broker Commission & RERA Rules", "broker", "broker_commission.txt", "Channel partner brokerage is 2% on agreement registration. Leads must be registered 24h before site visit."),
        ],
        "flows": [
            ("Buyer Lead & Site Visit Flow", "customer"),
            ("Broker Lead Registration Flow", "broker"),
        ],
        "customers": [
            ("Rohan Malhotra", "+919866600001", "rohan.buyer@example.com", "customer", "Looking for 3BHK near Metro, budget 95L.", 2500000),
            ("Apex Realty Brokers", "+919866600002", "apex.broker@example.com", "broker", "Gold channel partner.", 500000),
        ],
    },
    {
        "key": "finance",
        "owner_email": "prem.finance@gindiahr.com",
        "tenant_name": "FinServe Wealth & Loans",
        "tenant_slug": "finserve-advisors",
        "industry": "finance",
        "brand_color": "#0f766e",
        "agent_name": "Puruva Finance AI",
        "agent_slug": "puruva-finance-ai",
        "public_slug": "puruva-finance",
        "system_prompt": (
            "You are Puruva, an AI Financial & Loan Advisor for FinServe. "
            "Qualify loan/insurance leads, analyze eligibility & EMI options, schedule advisor calls, "
            "and collect processing fees or SIP payments securely."
        ),
        "roles": [
            ("customer", "Applicant / Policyholder", "Retail borrowers and insurance customers."),
            ("dsa", "Loan Agent / DSA", "Direct Selling Agents submitting customer applications."),
        ],
        "rag_groups": [
            ("Loan Products & Interest Rates", "customer", "finance_loans.txt", "Home Loan from 8.45% p.a., Personal Loan from 10.75% p.a., Health Insurance plans from Rs 599/month. Instant KYC via PAN + Aadhaar."),
            ("DSA Payout & Approval Matrix", "dsa", "dsa_payouts.txt", "DSA payout is 0.6% on Home Loans and 1.8% on Personal Loans disbursed before month-end."),
        ],
        "flows": [
            ("Loan Eligibility & KYC Follow-Up Flow", "customer"),
            ("DSA Application Submission Flow", "dsa"),
        ],
        "customers": [
            ("Ananya Verma", "+919877700001", "ananya.fin@example.com", "customer", "Salaried applicant, interested in 40L Home Loan.", 100000),
            ("Suresh DSA", "+919877700002", "suresh.dsa@example.com", "dsa", "Active loan partner.", 320000),
        ],
    },
    {
        "key": "salon",
        "owner_email": "prem.salon@gindiahr.com",
        "tenant_name": "Glow Salon & Wellness",
        "tenant_slug": "glow-wellness",
        "industry": "wellness",
        "brand_color": "#db2777",
        "agent_name": "Puruva Wellness Concierge",
        "agent_slug": "puruva-salon-ai",
        "public_slug": "puruva-salon",
        "system_prompt": (
            "You are Puruva, an AI Concierge for Glow Salon & Wellness. "
            "Recommend beauty/spa services, book stylist appointments, sell membership packages, "
            "collect booking payments, and schedule post-visit care follow-ups."
        ),
        "roles": [
            ("customer", "Salon Client", "Guests booking hair, skin, and spa appointments."),
            ("stylist", "Stylist / Therapist", "Internal salon specialists checking schedules."),
        ],
        "rag_groups": [
            ("Salon Services & Package Menu", "customer", "salon_menu.txt", "Haircut & Styling Rs 799, Keratin Spa Rs 3,499, HydraFacial Rs 2,999. Gold Membership Rs 4,999 gives 20% off all services."),
            ("Stylist Commission & Shift Policy", "stylist", "stylist_policy.txt", "Senior stylists earn 25% service commission and 10% on retail haircare product sales."),
        ],
        "flows": [
            ("Salon Appointment & Package Flow", "customer"),
            ("Stylist Daily Roster Flow", "stylist"),
        ],
        "customers": [
            ("Meera Nair", "+919888800001", "meera.glow@example.com", "customer", "Gold member, prefers weekend morning slots.", 499900),
            ("Kabir Stylist", "+919888800002", "kabir.stylist@example.com", "stylist", "Senior hair specialist.", 150000),
        ],
    },
    {
        "key": "auto",
        "owner_email": "prem.auto@gindiahr.com",
        "tenant_name": "EVCare Motors & Service",
        "tenant_slug": "evcare-motors",
        "industry": "automotive",
        "brand_color": "#1d4ed8",
        "agent_name": "Puruva Auto Advisor",
        "agent_slug": "puruva-auto-ai",
        "public_slug": "puruva-auto",
        "system_prompt": (
            "You are Puruva, an AI Automotive & EV Advisor for EVCare Motors. "
            "Book test drives and service appointments, quote spare parts & accessories, "
            "collect service advance payments, and follow up on vehicle delivery."
        ),
        "roles": [
            ("customer", "Vehicle Owner / Buyer", "Car & EV owners booking service or test drives."),
            ("technician", "Service Advisor / Tech", "Workshop staff checking job cards and parts stock."),
        ],
        "rag_groups": [
            ("EV Test Drive & Periodic Service Rates", "customer", "auto_service.txt", "Periodic EV Inspection Rs 1,499, AC & Battery Health Check Rs 999. Free pickup & drop within 10 km."),
            ("Workshop Job Card & Parts SOP", "technician", "workshop_sop.txt", "Always attach pre-service photos and get customer WhatsApp approval before replacing parts above Rs 3,000."),
        ],
        "flows": [
            ("Test Drive & Service Booking Flow", "customer"),
            ("Technician Estimate Approval Flow", "technician"),
        ],
        "customers": [
            ("Arjun Kapoor", "+919899900001", "arjun.ev@example.com", "customer", "Owns EV SUV, due for 10,000 km service.", 200000),
            ("Manoj Advisor", "+919899900002", "manoj.tech@example.com", "technician", "Lead EV diagnostic advisor.", 90000),
        ],
    },
    {
        "key": "legal",
        "owner_email": "prem.legal@gindiahr.com",
        "tenant_name": "LexCorp Legal & CA",
        "tenant_slug": "lexcorp-advisory",
        "industry": "legal",
        "brand_color": "#334155",
        "agent_name": "Puruva Legal & Tax AI",
        "agent_slug": "puruva-legal-ai",
        "public_slug": "puruva-legal",
        "system_prompt": (
            "You are Puruva, an AI Intake & Advisory Assistant for LexCorp Legal & CA. "
            "Capture client legal/tax requirements, analyze urgency, book advocate/CA consultations, "
            "collect retainer fees, and follow up on compliance documents."
        ),
        "roles": [
            ("customer", "Client / Founder", "Businesses and individuals seeking legal or CA services."),
            ("associate", "Advocate / CA Associate", "Internal legal and tax team members."),
        ],
        "rag_groups": [
            ("Legal & Tax Consultation Packages", "customer", "legal_packages.txt", "GST & Company Incorporation Rs 7,999, Contract Review Rs 2,999, 30-min Advocate Consultation Rs 1,499."),
            ("Internal Compliance & Filing Checklist", "associate", "compliance_sop.txt", "Collect COI, PAN, and Board Resolution before filing ROC annual returns."),
        ],
        "flows": [
            ("Client Intake & Retainer Payment Flow", "customer"),
            ("Associate Document Follow-Up Flow", "associate"),
        ],
        "customers": [
            ("Vikram Startup", "+919810100001", "vikram.founder@example.com", "customer", "Needs Pvt Ltd incorporation + GST.", 300000),
            ("Adv. Pooja", "+919810100002", "pooja.adv@example.com", "associate", "Corporate law associate.", 120000),
        ],
    },
    {
        "key": "food",
        "owner_email": "prem.food@gindiahr.com",
        "tenant_name": "SpiceCraft Kitchen",
        "tenant_slug": "spicecraft-kitchen",
        "industry": "food",
        "brand_color": "#ea580c",
        "agent_name": "Puruva Food Concierge",
        "agent_slug": "puruva-food-ai",
        "public_slug": "puruva-food",
        "system_prompt": (
            "You are Puruva, an AI Ordering & Dining Concierge for SpiceCraft Kitchen. "
            "Take food/catering product orders, reserve dining tables, collect UPI/wallet payments, "
            "and follow up for delivery feedback."
        ),
        "roles": [
            ("customer", "Diner / Order Customer", "Customers ordering food or reserving tables."),
            ("rider", "Delivery Partner", "Riders picking up and delivering kitchen orders."),
        ],
        "rag_groups": [
            ("Menu, Combos & Catering Pricing", "customer", "food_menu.txt", "Royal Thali Rs 349, Paneer Tikka Platter Rs 299, Corporate Lunch Box Rs 249. Free delivery above Rs 499."),
            ("Kitchen Dispatch & Rider SOP", "rider", "rider_dispatch.txt", "Verify tamper-seal sticker at pickup and collect OTP on cash-on-delivery orders."),
        ],
        "flows": [
            ("Food Order, Table Booking & Payment Flow", "customer"),
            ("Rider Pickup & Delivery Flow", "rider"),
        ],
        "customers": [
            ("Sneha Verma", "+919810200001", "sneha.food@example.com", "customer", "Orders corporate lunch boxes weekly.", 150000),
            ("Deepak Rider", "+919810200002", "deepak.rider@example.com", "rider", "Top delivery partner.", 80000),
        ],
    },
    {
        "key": "travelpackages",
        "owner_email": "prem.travelpackages@gindiahr.com",
        "tenant_name": "Wanderlust Travel & Holidays",
        "tenant_slug": "wanderlust-travels",
        "industry": "travel",
        "brand_color": "#0ea5e9",
        "agent_name": "Puruva Travel Planner",
        "agent_slug": "puruva-travel-ai",
        "public_slug": "puruva-travel",
        "system_prompt": (
            "You are Puruva, a personalized AI Holiday & Travel Package Consultant for Wanderlust Travel & Holidays. "
            "Recommend destinations from verified package documents, present day-by-day itineraries and quotations, "
            "book packages, generate payment links, and schedule trip follow-ups."
        ),
        "roles": [
            ("customer", "Traveler / Holidaymaker", "Travelers looking for holiday packages, itineraries, and quotes."),
            ("travel_agent", "B2B Travel Partner", "Registered travel partners checking commissions and group bookings."),
        ],
        "rag_groups": [
            (
                "Kashmir Honeymoon & Family Package",
                "customer",
                "kashmir_package.txt",
                "Kashmir 5N/6D Paradise Package Rs 18,500 per person. Day 1: Srinagar Dal Lake Shikara; Day 2: Gulmarg Gondola; Day 3: Pahalgam Valley; Day 4: Sonamarg; Day 5: Houseboat stay; Day 6: Departure. Includes 4-star hotels, breakfast, dinner & cab.",
            ),
            (
                "Goa Beach & Adventure Package",
                "customer",
                "goa_package.txt",
                "Goa 3N/4D Beach Escape Rs 12,999 per person. Day 1: North Goa Beaches & Baga; Day 2: Dudhsagar Waterfall & Spice Plantation; Day 3: South Goa Cruise & Sunset; Day 4: Departure. Includes resort stay, breakfast & airport transfers.",
            ),
            (
                "Manali & Kerala Holiday Packages",
                "customer",
                "manali_kerala_packages.txt",
                "Manali 4N/5D Snow Retreat Rs 14,500 per person (Solang Valley, Rohtang, Mall Road). Kerala 4N/5D Backwaters Rs 16,900 per person (Munnar tea gardens, Alleppey houseboat).",
            ),
            (
                "B2B Travel Partner Commission Policy",
                "travel_agent",
                "travel_partner_policy.txt",
                "B2B travel partners earn 10% flat commission on domestic packages and 12% on international group bookings settled weekly.",
            ),
        ],
        "flows": [
            ("Travel Discovery, Itinerary, Quote & Booking Flow", "customer"),
            ("B2B Partner Booking & Commission Flow", "travel_agent"),
        ],
        "customers": [
            ("Riya & Karan", "+919810300001", "riya.travel@example.com", "customer", "Interested in 5N/6D Kashmir honeymoon package.", 500000),
            ("Global Tours Partner", "+919810300002", "partner.tours@example.com", "travel_agent", "B2B agency partner.", 250000),
        ],
    },
]


def _default_flow_graph(title: str, role: str) -> tuple[list[dict], list[dict]]:
    nodes = [
        {"id": "1", "type": "trigger", "position": {"x": 80, "y": 40}, "data": {"label": f"Start ({role})"}},
        {"id": "2", "type": "ai_reply", "position": {"x": 80, "y": 140}, "data": {"label": f"Capture & Analyze Lead ({role} KB)"}},
        {"id": "3", "type": "ai_reply", "position": {"x": 80, "y": 240}, "data": {"label": f"Book / Collect Payment ({title})"}},
        {"id": "4", "type": "end", "position": {"x": 80, "y": 340}, "data": {"label": "Schedule Follow-Up & Close"}},
    ]
    edges = [
        {"id": "e1-2", "source": "1", "target": "2"},
        {"id": "e2-3", "source": "2", "target": "3"},
        {"id": "e3-4", "source": "3", "target": "4"},
    ]
    return nodes, edges


INDUSTRY_ROLE_TOOLS: dict[str, list[tuple[str, str, str, str, str, str]]] = {
    # key -> [(name, method, path, audience_role, description, ai_reaction)]
    "cab": [
        ("estimate_cab_fare", "POST", "/api/cab/estimate", "customer", "Estimate cab fare by pickup, drop & distance", "Share estimated fare clearly and ask to confirm cab booking."),
        ("create_cab_booking", "POST", "/api/cab/bookings", "customer", "Book a cab ride for a customer", "Confirm booking ID {{booking_id}} and offer payment link."),
        ("get_driver_earnings", "GET", "/api/cab/driver/earnings", "driver", "Check driver daily trips and weekly payout", "Share today's trips and earnings summary with the driver."),
        ("get_corporate_invoice", "GET", "/api/cab/corporate/invoice", "corporate", "Fetch monthly corporate GST ride invoice", "Share invoice number and total rides clearly."),
    ],
    "hotel": [
        ("book_hotel_room", "POST", "/api/hotel/customer/book-room", "customer", "Book Deluxe or Suite hotel room", "Confirm room booking {{booking_id}} and total tariff."),
        ("get_housekeeping_tasks", "GET", "/api/hotel/staff/housekeeping", "staff", "Check pending housekeeping room tasks", "List pending rooms and VIP check-in priority."),
    ],
    "hospital": [
        ("list_hospital_doctors", "GET", "/api/hospital/doctors", "patient", "List available doctors and next OPD slots", "Share available doctors and ask which slot the patient prefers."),
        ("book_appointment", "POST", "/api/hospital/appointments", "patient", "Book OPD doctor appointment", "Confirm appointment {{appointment_id}} with the doctor and slot."),
        ("get_doctor_queue", "GET", "/api/hospital/doctor/patient-queue", "doctor", "Check waiting patients in OPD queue", "Inform doctor of waiting count and next patient token."),
    ],
    "school": [
        ("list_school_courses", "GET", "/api/school/courses", "student", "List available classes and fee structure", "Present classes and fees clearly."),
        ("get_parent_fee_status", "GET", "/api/school/parent/fee-status", "parent", "Check student pending term fee status", "Share pending fee amount and due date, and offer payment link."),
    ],
    "shop": [
        ("place_shop_order", "POST", "/api/shop/customer/place-order", "customer", "Place e-commerce product order", "Confirm order {{order_id}} and total amount."),
        ("get_vendor_payout", "GET", "/api/shop/vendor/payout-status", "vendor", "Check seller pending settlement payout", "Share pending settlement amount and next payout date."),
    ],
    "realestate": [
        ("book_site_visit", "POST", "/api/realestate/customer/book-site-visit", "customer", "Book a property site visit", "Confirm site visit {{booking_id}} and project details."),
        ("check_broker_commission", "GET", "/api/realestate/broker/register-lead", "broker", "Check broker registered leads and commission", "Share registered leads count and earned commission."),
    ],
    "finance": [
        ("check_loan_eligibility", "POST", "/api/finance/customer/check-eligibility", "customer", "Check home/personal loan eligibility", "Share pre-approved eligible amount and interest rate."),
        ("get_dsa_payout", "GET", "/api/finance/dsa/payout-status", "dsa", "Check DSA loan disbursement payout", "Share disbursed volume and payout due."),
    ],
    "salon": [
        ("book_salon_slot", "POST", "/api/salon/customer/book-appointment", "customer", "Book hair/skin/spa appointment", "Confirm salon appointment {{booking_id}} and slot."),
        ("get_stylist_roster", "GET", "/api/salon/stylist/roster", "stylist", "Check stylist daily appointment roster", "Share today's appointment count and next client."),
    ],
    "auto": [
        ("book_auto_service", "POST", "/api/auto/customer/book-service", "customer", "Book EV/car periodic service", "Confirm service booking {{booking_id}} and estimate."),
        ("get_job_card", "GET", "/api/auto/technician/job-card", "technician", "Inspect workshop EV job card", "Share vehicle battery health and approval status."),
    ],
    "legal": [
        ("book_legal_consult", "POST", "/api/legal/customer/book-consultation", "customer", "Book advocate/CA consultation", "Confirm consultation {{booking_id}} and retainer fee."),
        ("get_filing_checklist", "GET", "/api/legal/associate/filing-checklist", "associate", "Get compliance filing document checklist", "List required compliance documents and due days."),
    ],
    "food": [
        ("place_food_order", "POST", "/api/food/customer/place-order", "customer", "Place food or catering order", "Confirm order {{order_id}}, total, and ETA."),
        ("get_rider_pickup", "GET", "/api/food/rider/pickup-status", "rider", "Check ready kitchen orders & pickup OTP", "Share ready order IDs and pickup OTP."),
    ],
    "travelpackages": [
        ("book_travel_package", "POST", "/api/travel/customer/book-package", "customer", "Book a holiday travel package and generate trip quotation & payment link", "Share booking ID {{booking_id}}, quotation INR {{quotation_inr}}, payment link {{payment_link}}, and offer itinerary follow-up."),
        ("get_travel_agent_commission", "GET", "/api/travel/agent/commission", "travel_agent", "Check B2B travel partner monthly bookings and commission payout", "Share monthly bookings count and commission payout due."),
    ],
}


async def _ensure_tenant_business_tools(
    session: AsyncSession, *, tenant_id, agent_id, key: str
) -> None:
    existing_conn = (
        await session.execute(
            select(ApiConnection.id).where(ApiConnection.tenant_id == tenant_id).limit(1)
        )
    ).scalar_one_or_none()
    if existing_conn is not None:
        return

    tool_defs = INDUSTRY_ROLE_TOOLS.get(key, [])
    if not tool_defs:
        return

    conn = ApiConnection(
        tenant_id=tenant_id,
        name=f"{key.title()} Business API",
        base_url="http://business-api:8001",
    )
    session.add(conn)
    await session.flush()

    for t_name, t_method, t_path, t_role, t_desc, ai_react in tool_defs:
        tool = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name=t_name,
            description=t_desc,
            http_method=t_method,
            path=t_path,
            parameters_schema={"type": "object", "properties": {}},
            risk_level="read" if t_method == "GET" else "write",
            status="approved",
            audience_role=t_role,
            event_hooks_json={
                "on_success": {
                    "email": {"enabled": True, "subject": f"{t_name.replace('_', ' ').title()} Update", "template": f"Hi {{{{customer_name}}}}, {t_desc} completed successfully."},
                    "sms": {"enabled": True, "template": f"{t_name} update: completed."},
                    "whatsapp": {"enabled": True, "template_name": "service_update", "message": f"Update from {key.title()}: {t_desc} done."},
                    "ai_reaction": ai_react,
                },
                "on_failure": {
                    "email": {"enabled": False, "subject": "", "template": ""},
                    "sms": {"enabled": False, "template": ""},
                    "whatsapp": {"enabled": False, "template_name": "", "message": ""},
                    "ai_reaction": "Apologize politely and offer to connect a human specialist.",
                },
            },
        )
        session.add(tool)
        await session.flush()
        if agent_id is not None:
            session.add(AgentTool(tenant_id=tenant_id, agent_id=agent_id, tool_id=tool.id))


async def _ensure_tenant_staff_users(
    session: AsyncSession,
    *,
    tenant_id,
    owner_email: str,
    key: str,
    common_pw_hash: str,
) -> None:
    staff_defs = [
        (owner_email, f"Prem ({key.title()} Owner)", "owner"),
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
        exists_mem = (
            await session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.user_id == u.id,
                )
            )
        ).scalar_one_or_none()
        if exists_mem is None:
            session.add(
                TenantMembership(
                    tenant_id=tenant_id,
                    user_id=u.id,
                    role=role_name,
                    allowed_menus_json=DEFAULT_ROLE_MENUS[role_name],
                )
            )


async def _ensure_tenant_rag_groups(
    session: AsyncSession,
    *,
    tenant_id,
    tenant_slug: str,
    agent_id,
    rag_groups: list[tuple[str, str, str, str]],
) -> None:
    existing_kbs = {
        k.name: k
        for k in (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant_id))
        ).scalars().all()
    }
    for kb_name, kb_role, doc_name, doc_text in rag_groups:
        kb = existing_kbs.get(kb_name)
        if kb is None:
            kb = KnowledgeBase(
                tenant_id=tenant_id,
                name=kb_name,
                audience_role=kb_role,
                embedding_provider="mock",
                embedding_model="text-embedding-3-small",
                embedding_dimensions=128,
            )
            session.add(kb)
            await session.flush()
            if agent_id is not None:
                session.add(AgentKnowledgeBase(tenant_id=tenant_id, agent_id=agent_id, knowledge_base_id=kb.id))

        has_doc = (
            await session.execute(
                select(Document.id).where(Document.knowledge_base_id == kb.id).limit(1)
            )
        ).scalar_one_or_none()
        if has_doc is None:
            doc = Document(
                tenant_id=tenant_id,
                knowledge_base_id=kb.id,
                filename=doc_name,
                content_type="text/plain",
                storage_path=f"seed://{tenant_slug}/{doc_name}",
                status="pending",
            )
            session.add(doc)
            await session.flush()
            job = IngestionJob(
                tenant_id=tenant_id,
                knowledge_base_id=kb.id,
                document_id=doc.id,
                status="queued",
            )
            session.add(job)
            await session.flush()
            await run_ingestion_job(session, job_id=job.id, file_bytes=doc_text.encode("utf-8"))


async def _ensure_tenant_customers(
    session: AsyncSession,
    *,
    tenant_id,
    customers: list[tuple[str, str, str, str, str, int]],
) -> None:
    existing_phones = {
        p
        for p in (
            await session.execute(
                select(CustomerProfile.external_user_id).where(CustomerProfile.tenant_id == tenant_id)
            )
        ).scalars().all()
    }
    for c_name, c_phone, c_email, c_role, c_mem, c_bal in customers:
        if c_phone not in existing_phones:
            session.add(
                CustomerProfile(
                    tenant_id=tenant_id,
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
                exists_wallet = (
                    await session.execute(
                        select(WalletAccount.id).where(
                            WalletAccount.tenant_id == tenant_id,
                            WalletAccount.owner_id == c_phone,
                        )
                    )
                ).scalar_one_or_none()
                if exists_wallet is None:
                    session.add(
                        WalletAccount(
                            tenant_id=tenant_id,
                            owner_type="customer",
                            owner_id=c_phone,
                            currency="INR",
                            balance_minor=c_bal,
                        )
                    )


async def _ensure_tenant_chat_history(
    session: AsyncSession,
    *,
    tenant_id,
    agent_id,
    tenant_name: str,
    customers: list[tuple[str, str, str, str, str, int]],
) -> None:
    if agent_id is None or not customers:
        return
    has_conv = (
        await session.execute(
            select(Conversation.id).where(Conversation.tenant_id == tenant_id).limit(1)
        )
    ).scalar_one_or_none()
    if has_conv is not None:
        return

    for idx, (c_name, c_phone, _c_email, c_role, c_mem, _c_bal) in enumerate(customers[:3]):
        channel = "whatsapp" if idx % 2 == 1 else "web_public"
        conv = Conversation(
            tenant_id=tenant_id,
            agent_id=agent_id,
            channel=channel,
            external_user_id=c_phone,
            title=f"{c_name} ({c_role}) - {tenant_name}",
            status="ai_active",
        )
        session.add(conv)
        await session.flush()
        session.add_all(
            [
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    role="user",
                    content=f"Hi, I am {c_name} ({c_role}). Can you help me with: {c_mem}",
                ),
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    role="assistant",
                    content=(
                        f"Hello {c_name}! Welcome to {tenant_name}. I have loaded your {c_role} profile and "
                        f"knowledge base. How would you like to proceed today?"
                    ),
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    input_tokens=48,
                    output_tokens=36,
                    latency_ms=320,
                ),
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    role="user",
                    content="Please share the latest pricing, policy details, and next available slot.",
                ),
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conv.id,
                    role="assistant",
                    content=(
                        f"Sure {c_name}! Based on our {c_role} guidelines for {tenant_name}, I can share the "
                        "complete breakdown and send a booking confirmation or payment link right away."
                    ),
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    input_tokens=62,
                    output_tokens=44,
                    latency_ms=345,
                ),
            ]
        )


async def ensure_5_industry_tenants(session: AsyncSession) -> None:
    """Idempotently seed all industry tenants, staff users, roles, RAG docs, flows, customers & chats."""
    common_pw_hash = hash_password("12345678")

    for spec in INDUSTRY_TENANT_SPECS:
        t_slug = str(spec["tenant_slug"])
        tenant = (await session.execute(select(Tenant).where(Tenant.slug == t_slug))).scalar_one_or_none()
        key = str(spec["key"])
        rag_groups = list(spec["rag_groups"]) + [
            (
                f"{spec['tenant_name']} General Policy & FAQ",
                "all",
                f"{t_slug}_general_faq.txt",
                f"Welcome to {spec['tenant_name']}. Support hours: 9 AM - 9 PM IST. Instant WhatsApp, Email & Payment Link support available for all users.",
            )
        ]
        if tenant is not None:
            ag_id = (
                await session.execute(select(Agent.id).where(Agent.tenant_id == tenant.id).limit(1))
            ).scalar_one_or_none()
            specialist_agents = (
                await session.execute(
                    select(Agent).where(
                        Agent.tenant_id == tenant.id,
                        Agent.slug.in_(["sales-qualifier", "followup-outreach", "support-booking"]),
                        Agent.is_public == True,  # noqa: E712
                    )
                )
            ).scalars().all()
            for sp_ag in specialist_agents:
                sp_ag.is_public = False
            if ag_id is not None:
                has_cfg = (
                    await session.execute(
                        select(AgentScheduleConfig.id).where(AgentScheduleConfig.agent_id == ag_id)
                    )
                ).scalar_one_or_none()
                if has_cfg is None:
                    session.add(
                        AgentScheduleConfig(
                            agent_id=ag_id,
                            tenant_id=tenant.id,
                            persona_tone="problem_solver",
                            persona_goal=f"Deliver accurate {key} solutions, quotes, and bookings using {spec['tenant_name']} RAG & Business APIs.",
                            guardrails=f"Never fabricate {key} prices, availability, or policies. Always cite verified KB/API results.",
                        )
                    )
            await _ensure_tenant_staff_users(
                session,
                tenant_id=tenant.id,
                owner_email=str(spec["owner_email"]),
                key=key,
                common_pw_hash=common_pw_hash,
            )
            await _ensure_tenant_rag_groups(
                session,
                tenant_id=tenant.id,
                tenant_slug=t_slug,
                agent_id=ag_id,
                rag_groups=rag_groups,
            )
            await _ensure_tenant_customers(
                session,
                tenant_id=tenant.id,
                customers=list(spec["customers"]),
            )
            await _ensure_tenant_chat_history(
                session,
                tenant_id=tenant.id,
                agent_id=ag_id,
                tenant_name=str(spec["tenant_name"]),
                customers=list(spec["customers"]),
            )
            await _ensure_tenant_business_tools(session, tenant_id=tenant.id, agent_id=ag_id, key=key)
            await session.commit()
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
        await _ensure_tenant_staff_users(
            session,
            tenant_id=tenant.id,
            owner_email=str(spec["owner_email"]),
            key=key,
            common_pw_hash=common_pw_hash,
        )

        # 2. Seed Public AI Agent
        agent = Agent(
            tenant_id=tenant.id,
            name=str(spec["agent_name"]),
            slug=str(spec["agent_slug"]),
            public_slug=str(spec["agent_slug"]),
            industry=key,
            system_prompt=str(
                spec.get("system_prompt")
                or f"You are {spec['agent_name']}, a trained {key} specialist for {spec['tenant_name']}. Solve user queries end-to-end using verified RAG docs and tools."
            ),
            is_public=True,
            status="active",
        )
        session.add(agent)
        await session.flush()
        session.add(
            AgentScheduleConfig(
                agent_id=agent.id,
                tenant_id=tenant.id,
                persona_tone="problem_solver",
                persona_goal=f"Deliver accurate {key} solutions, quotes, and bookings using {spec['tenant_name']} RAG & Business APIs.",
                guardrails=f"Never fabricate {key} prices, availability, or policies. Always cite verified KB/API results.",
            )
        )

        # 3. Seed Industry Roles + Active Public Staff Roles + Default Public Role
        from app.core.role_catalog import default_audience_limits, seed_roles_for_tenant
        from app.database.models import TenantControlConfig

        await seed_roles_for_tenant(session, tenant_id=tenant.id, industry=key, overwrite_default=False)
        existing_r_keys = {
            r.role_key
            for r in (
                await session.execute(select(TenantRole).where(TenantRole.tenant_id == tenant.id))
            ).scalars().all()
        }
        first_role_key = spec["roles"][0][0] if spec["roles"] else "customer"
        for idx, (r_key, r_name, r_desc) in enumerate(spec["roles"]):
            if r_key in existing_r_keys:
                continue
            session.add(
                TenantRole(
                    tenant_id=tenant.id,
                    role_key=r_key,
                    display_name=r_name,
                    role_scope="audience",
                    industry=key,
                    description=r_desc,
                    is_default_public=(idx == 0),
                    is_active=True,
                    limits_json=default_audience_limits(r_key),
                )
            )
        ctrl_check = (
            await session.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant.id))
        ).scalar_one_or_none()
        if ctrl_check is None:
            session.add(TenantControlConfig(tenant_id=tenant.id, default_public_role=first_role_key))
        elif not ctrl_check.default_public_role or ctrl_check.default_public_role == "customer":
            ctrl_check.default_public_role = first_role_key

        # 4. Seed Role-Scoped RAG Knowledge Groups + Ingest Real Documents
        await _ensure_tenant_rag_groups(
            session,
            tenant_id=tenant.id,
            tenant_slug=t_slug,
            agent_id=agent.id,
            rag_groups=rag_groups,
        )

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

        # 6. Seed Sample Customers + Wallets + Chat History
        await _ensure_tenant_customers(
            session,
            tenant_id=tenant.id,
            customers=list(spec["customers"]),
        )
        await _ensure_tenant_chat_history(
            session,
            tenant_id=tenant.id,
            agent_id=agent.id,
            tenant_name=str(spec["tenant_name"]),
            customers=list(spec["customers"]),
        )

        await _ensure_tenant_business_tools(session, tenant_id=tenant.id, agent_id=agent.id, key=key)

        from app.database.models import TenantEmailConfig

        session.add(
            TenantEmailConfig(
                tenant_id=tenant.id,
                label=f"{spec['tenant_name']} Demo Email",
                provider="mock",
                from_name=str(spec["tenant_name"]),
                from_email=f"noreply@{key}-demo.in",
                reply_to_email=str(spec["owner_email"]),
                is_active=True,
                is_default=True,
                verification_status="verified",
            )
        )
        await session.commit()
