from typing import Any

INDUSTRY_BENCHMARKS: dict[str, dict[str, str]] = {
    "travelpackages": {
        "focus": "day-by-day itineraries, inclusions/exclusions, per-person pricing, and payment link generation",
        "risk": "quoting unverified hotel availability or omitting cancellation/seasonal surcharges",
    },
    "cab": {
        "focus": "pickup/drop fare estimates, vehicle type clarity, driver ETA, and OTP verification",
        "risk": "misquoting surge pricing or mixing driver payout data with passenger chats",
    },
    "hospital": {
        "focus": "doctor OPD schedules, appointment booking, department triage, and cashless TPA info",
        "risk": "giving medical diagnosis instead of scheduling a doctor or escalating emergencies",
    },
    "legal": {
        "focus": "consultation scheduling, compliance checklists, retainer fees, and document intake",
        "risk": "giving binding legal/tax advice without advocate/CA review",
    },
    "auto": {
        "focus": "EV/car service packages, test drive booking, job card estimates, and parts approval",
        "risk": "committing repair timelines without workshop bay confirmation",
    },
    "general": {
        "focus": "clear problem diagnosis, accurate RAG citations, lead capture, and smooth human handoff",
        "risk": "vague generic replies or fabricating pricing/policies",
    },
}


def analyze_agent_persona(
    *,
    name: str,
    industry: str,
    persona_tone: str,
    persona_goal: str,
    guardrails: str,
    system_prompt: str,
) -> dict[str, Any]:
    """Analyze a tenant's agent persona & prompt in English: returns Score, Pros, Cons, and Improved Draft."""
    ind_key = (industry or "general").strip().lower()
    bench = INDUSTRY_BENCHMARKS.get(ind_key, INDUSTRY_BENCHMARKS["general"])

    pros: list[str] = []
    cons: list[str] = []
    tips: list[str] = []
    score = 40

    prompt_l = (system_prompt or "").lower()
    goal_l = (persona_goal or "").lower()
    guard_l = (guardrails or "").lower()

    if len(system_prompt.strip()) >= 80:
        pros.append("Detailed system instructions give the model clear behavioral context.")
        score += 15
    else:
        cons.append("System prompt is too short (< 80 chars) — replies may sound generic or robotic.")

    if persona_goal.strip():
        pros.append(f"Clear primary goal defined ({persona_goal.strip()[:70]}).")
        score += 15
    else:
        cons.append("Missing Primary Goal / KPI — the agent won't know when a conversation is successful.")

    if guardrails.strip():
        pros.append("Explicit guardrails are set to prevent off-policy behavior.")
        score += 15
    else:
        cons.append(f"No Guardrails defined — high risk of {bench['risk']}.")

    if any(w in prompt_l + goal_l for w in ("rag", "knowledge", "document", "price", "quote", "book", "tool", "api")):
        pros.append("Prompt encourages grounded RAG lookup or tool/booking execution.")
        score += 10
    else:
        cons.append("Prompt does not instruct the agent to verify facts from RAG or Business APIs before answering.")

    if any(w in prompt_l + guard_l for w in ("escalate", "human", "handoff", "uncertain", "unsure")):
        pros.append("Includes a human escalation / handoff safety net so customers never get stuck.")
        score += 5
    else:
        cons.append("Missing human escalation rule — if the AI is unsure or a tool fails, the user could get stuck.")

    tips.append(f"For {ind_key.title()} industry, emphasize: {bench['focus']}.")
    tips.append(f"Always guard against: {bench['risk']}.")

    suggested_goal = persona_goal.strip() or (
        f"Resolve {ind_key} customer inquiries end-to-end by verifying {bench['focus']} via RAG & approved APIs, "
        "capturing lead contact details, and confirming next steps."
    )
    suggested_guardrails = guardrails.strip() or (
        f"Never fabricate prices or availability; avoid {bench['risk']}. "
        "If confidence is low or a tool fails, apologize briefly and offer human operator handoff."
    )
    suggested_prompt = (
        f"You are {name or 'Puruva'}, a {persona_tone.replace('_', ' ')} AI specialist for the {ind_key} industry.\n"
        f"Primary Objective: {suggested_goal}\n"
        f"Execution Rules:\n"
        f"1. Always check role-scoped RAG knowledge and approved Business APIs before quoting prices or policies.\n"
        f"2. Ask concise clarifying questions when key details (date, budget, contact) are missing.\n"
        f"3. {suggested_guardrails}"
    )

    return {
        "score": min(100, score),
        "industry": ind_key,
        "pros": pros,
        "cons": cons,
        "industry_tips": tips,
        "suggested_goal": suggested_goal,
        "suggested_guardrails": suggested_guardrails,
        "suggested_system_prompt": suggested_prompt,
    }
