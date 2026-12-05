"""Lab 11: Multi-Model Priority Resolution (Tenant Override -> Global Default -> Mock)."""


def resolve_model(agent_model: dict | None, global_models: list[dict]) -> dict:
    if agent_model and agent_model.get("is_active", True):
        return agent_model
    for m in global_models:
        if m.get("is_default"):
            return m
    return {"provider": "mock", "model_id": "mock-gpt-4o"}


if __name__ == "__main__":
    globals_ = [{"provider": "groq", "model_id": "llama-3.3-70b-versatile", "is_default": True}]
    tenant_custom = {"provider": "ollama", "model_id": "llama3.1:8b", "is_active": True}
    assert resolve_model(tenant_custom, globals_)["provider"] == "ollama"
    assert resolve_model(None, globals_)["provider"] == "groq"
    print("Lab 11 PASS.")
