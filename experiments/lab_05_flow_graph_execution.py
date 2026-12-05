"""Lab 05: Deterministic Flow Graph Traversal."""
NODES = {
    "start": {"type": "trigger", "next": "check_intent"},
    "check_intent": {"type": "condition", "branches": {"refund": "human_approval", "faq": "ai_reply"}},
    "human_approval": {"type": "approval", "next": "end"},
    "ai_reply": {"type": "llm", "next": "end"},
    "end": {"type": "end"},
}


def trace_flow(intent: str) -> list[str]:
    cur = "start"
    path = [cur]
    while cur != "end":
        node = NODES[cur]
        if node["type"] == "condition":
            cur = node["branches"].get(intent, "ai_reply")
        else:
            cur = node["next"]
        path.append(cur)
    return path


if __name__ == "__main__":
    print("Refund path:", " -> ".join(trace_flow("refund")))
    print("FAQ path:", " -> ".join(trace_flow("faq")))
    assert trace_flow("refund") == ["start", "check_intent", "human_approval", "end"]
    print("Lab 05 PASS.")
