"""Optional per-installation settings, excluded from version control."""
import json
from pathlib import Path

from .core import key

path = Path(__file__).resolve().parents[1] / "preferences.local.json"
settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
ROLES = {
    key(name): role
    for role, names in settings.get("roles", {}).items()
    for name in names
}
