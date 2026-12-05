from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PluginToolDef:
    name: str
    description: str
    parameters_schema: dict[str, Any]
    risk_level: str = "read"


@dataclass
class PluginManifest:
    plugin_id: str
    name: str
    version: str
    category: str
    description: str
    credential_fields: list[str] = field(default_factory=list)
    tools: list[PluginToolDef] = field(default_factory=list)


class BasePlugin(ABC):
    """Contract for all Tier 1 platform-built plugins."""

    manifest: PluginManifest

    def validate_credentials(self, credentials: dict[str, Any]) -> None:
        missing = [f for f in self.manifest.credential_fields if not credentials.get(f)]
        if missing:
            raise ValueError(f"Missing required credential fields: {', '.join(missing)}")

    @abstractmethod
    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a tool exposed by this plugin."""
