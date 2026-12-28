"""The documentation: links lead somewhere, and pages in the settings exist."""

import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).parent.parent
TEXTS = ROOT / "custom_components/assist_butler/translations"
WEB = "https://github.com/777Timo/assist-butler/blob/main/"
IMAGES = "https://raw.githubusercontent.com/777Timo/assist-butler/main/"
PAGES = [ROOT / "README.md", ROOT / "README.en.md", *ROOT.glob("docs/*/*.md")]


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_links(page):
    """HACS shows the README, too, so links there are complete."""
    text = page.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)]+)\)", text) + re.findall(r'src="([^"]+)"', text)
    for link in links:
        if link.startswith((WEB, IMAGES)):
            target = ROOT / link.removeprefix(WEB).removeprefix(IMAGES)
        elif link.startswith("https://"):
            continue
        else:
            assert page.parent != ROOT
            target = page.parent / link
        assert target.exists(), link


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_menus(page):
    """Every "Configure → Devices → Labels" can be clicked."""
    german = page.name == "README.md" or page.parent.name == "de"
    path = TEXTS / ("de.json" if german else "en.json")
    steps = json.loads(path.read_text(encoding="utf-8"))["options"]["step"]
    menus = {
        name: options
        for name, step in steps.items()
        if (options := step.get("menu_options"))
    }
    start = "Konfigurieren" if german else "Configure"
    text = page.read_text(encoding="utf-8")
    for way in re.findall(rf"\*\*{start} → ([^*]+)\*\*", text):
        menu = "init"
        for label in way.split(" → "):
            found = [key for key, name in menus[menu].items() if name == label]
            assert found, way
            menu = found[0]


def test_both_languages():
    """Every page exists in both. What is new is in the changelog in English."""
    german = {page.name for page in ROOT.glob("docs/de/*.md")}
    assert "neu.md" in german
    assert len(german - {"neu.md"}) == len(list(ROOT.glob("docs/en/*.md")))
