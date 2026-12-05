from app.database.models import ApiTool


def requires_tool_confirmation(tool: ApiTool) -> bool:
    """Single authoritative policy engine for Swagger/OpenAPI tool confirmation.

    All write/mutating (POST/PUT/PATCH/DELETE), write_confirm, sensitive, and restricted
    operations require confirmation by default unless a tenant admin explicitly sets
    risk_level='write' (or 'read') with requires_confirmation=False.
    """
    if bool(tool.requires_confirmation):
        return True
    if tool.risk_level in {"write_confirm", "sensitive", "restricted"}:
        return True
    if tool.http_method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and tool.risk_level not in {"read", "write"}:
        return True
    return False
