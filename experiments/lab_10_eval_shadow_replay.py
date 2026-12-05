"""Lab 10: Prompt Shadow Replay & Eval Keyword Scoring."""
EVAL_CASES = [
    {"query": "What is consultation fee?", "expected_keywords": ["500", "fee"]},
    {"query": "Can I book Saturday?", "expected_keywords": ["saturday", "slot"]},
]


def score_reply(reply: str, expected_keywords: list[str]) -> float:
    low = reply.lower()
    hits = sum(1 for kw in expected_keywords if kw in low)
    return hits / max(1, len(expected_keywords))


if __name__ == "__main__":
    candidate_replies = [
        "Our consultation fee is INR 500.",
        "Yes, Saturday slots are open from 10 AM.",
    ]
    scores = [score_reply(r, c["expected_keywords"]) for r, c in zip(candidate_replies, EVAL_CASES, strict=True)]
    print("Eval case scores:", scores)
    assert sum(scores) / len(scores) == 1.0
    print("Lab 10 PASS.")
