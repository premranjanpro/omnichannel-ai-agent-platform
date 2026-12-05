"""Lab 01: Tenant Isolation Check — verifies cross-tenant data access is always rejected."""
from uuid import uuid4


def fetch_agent_for_tenant(agents_db: dict[str, dict], agent_id: str, requester_tenant_id: str) -> dict:
    rec = agents_db.get(agent_id)
    if not rec or rec["tenant_id"] != requester_tenant_id:
        raise PermissionError(f"404/403: tenant {requester_tenant_id} cannot access {agent_id}")
    return rec


if __name__ == "__main__":
    t_a, t_b = str(uuid4()), str(uuid4())
    ag_id = str(uuid4())
    db = {ag_id: {"id": ag_id, "tenant_id": t_a, "name": "Alpha Bot"}}
    assert fetch_agent_for_tenant(db, ag_id, t_a)["name"] == "Alpha Bot"
    try:
        fetch_agent_for_tenant(db, ag_id, t_b)
        raise AssertionError("Cross-tenant leak!")
    except PermissionError as exc:
        print("Lab 01 PASS:", exc)
