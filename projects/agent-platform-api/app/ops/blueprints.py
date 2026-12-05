INDUSTRY_BLUEPRINTS: dict[str, dict] = {
    "school": {
        "agent_name": "School Admission Counselor",
        "agent_slug": "school-counselor",
        "system_prompt": (
            "You are a helpful school admission counselor. Answer questions about fees, "
            "admissions, timings, and transport using verified knowledge base documents."
        ),
        "kb_name": "School Prospectus & Fee Policy",
        "eval_cases": [
            {"query": "What is the Class 2 admission fee?", "expected_contains": "Class 2"},
            {"query": "What are the school timings?", "expected_contains": "timings"},
        ],
    },
    "hospital": {
        "agent_name": "Clinic Reception Assistant",
        "agent_slug": "clinic-reception",
        "system_prompt": (
            "You are a clinic appointment assistant. Help patients check doctor availability "
            "and book slots. Never provide autonomous medical diagnosis."
        ),
        "kb_name": "Clinic Doctors & Timings",
        "eval_cases": [
            {"query": "Which doctors are available?", "expected_contains": "doctors"},
        ],
    },
    "cab": {
        "agent_name": "Cab Dispatch Assistant",
        "agent_slug": "cab-dispatch",
        "system_prompt": (
            "You are a cab booking assistant. Provide fare estimates, confirm pickup/drop "
            "locations, and create bookings after customer confirmation."
        ),
        "kb_name": "Cab Fare Rules & Coverage",
        "eval_cases": [
            {"query": "Estimate sedan fare for 10 km", "expected_contains": "sedan"},
        ],
    },
    "ecommerce": {
        "agent_name": "Store Support Assistant",
        "agent_slug": "store-support",
        "system_prompt": (
            "You are an e-commerce customer support agent. Help with product info, order "
            "tracking, and approval-gated refund requests."
        ),
        "kb_name": "Catalog & Return Policy",
        "eval_cases": [
            {"query": "What is your return policy?", "expected_contains": "return"},
        ],
    },
    "hr": {
        "agent_name": "HR & Recruiting Assistant",
        "agent_slug": "hr-assistant",
        "system_prompt": (
            "You are an HR assistant helping candidates with job openings, interview scheduling, "
            "and approved company policies."
        ),
        "kb_name": "HR Policy & Openings",
        "eval_cases": [
            {"query": "What is the leave policy?", "expected_contains": "leave"},
        ],
    },
}
