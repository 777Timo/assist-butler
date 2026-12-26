"""Print the requirements of the Home Assistant components used in the tests."""

import json
from pathlib import Path

import homeassistant.components

BASE = Path(homeassistant.components.__path__[0])
EXTRA = {"bleak", "bluetooth-adapters", "habluetooth"}  # used by the test fixtures


def collect(domain: str, seen: set[str], found: set[str]) -> None:
    """Add the requirements of a component and everything it depends on."""
    manifest = BASE / domain / "manifest.json"
    if domain in seen or not manifest.exists():
        return
    seen.add(domain)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    found.update(data.get("requirements", []))
    for other in (*data.get("dependencies", []), *data.get("after_dependencies", [])):
        collect(other, seen, found)


if __name__ == "__main__":
    requirements: set[str] = set(EXTRA)
    visited: set[str] = set()
    for name in ("assist_pipeline", "automation", "cover", "light"):
        collect(name, visited, requirements)
    print("\n".join(sorted(requirements)))
