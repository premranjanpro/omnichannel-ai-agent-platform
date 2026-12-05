import importlib
import pkgutil
from pathlib import Path

from app.plugins.base import BasePlugin

_REGISTRY: dict[str, BasePlugin] = {}


def discover_plugins() -> dict[str, BasePlugin]:
    """Auto-discover all BasePlugin subclasses in app.plugins.builtin."""
    if _REGISTRY:
        return _REGISTRY

    builtin_dir = Path(__file__).resolve().parent / "builtin"
    for module_info in pkgutil.iter_modules([str(builtin_dir)]):
        if module_info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"app.plugins.builtin.{module_info.name}")
        for attr in vars(mod).values():
            if (
                isinstance(attr, type)
                and issubclass(attr, BasePlugin)
                and attr is not BasePlugin
            ):
                instance = attr()
                _REGISTRY[instance.manifest.plugin_id] = instance
    return _REGISTRY


def get_plugin(plugin_id: str) -> BasePlugin | None:
    return discover_plugins().get(plugin_id)
