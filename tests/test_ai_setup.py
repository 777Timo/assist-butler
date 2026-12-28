"""The guide people hand to an AI: nothing hidden, nothing outdated."""

import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).parent.parent
GUIDE = (ROOT / "AI_SETUP.md").read_text(encoding="utf-8")
BEGIN = "=== ASSIST BUTLER SETUP GUIDE, BEGIN ==="
END = "=== ASSIST BUTLER SETUP GUIDE, END ==="


def test_checksum():
    """The guides have the current one: shasum -a 256 AI_SETUP.md."""
    checksum = hashlib.sha256((ROOT / "AI_SETUP.md").read_bytes()).hexdigest()
    for guide in ("de/ki-anleitung.md", "en/ai-setup.md"):
        assert checksum in (ROOT / "docs" / guide).read_text(encoding="utf-8")


def test_nothing_hidden():
    """Plain characters and German umlauts only, no comments, no links to somewhere else."""
    assert set(re.findall(r"[^\n\x20-\x7eäöüÄÖÜß]", GUIDE)) == set()
    assert not re.search(r"<[!/a-zA-Z]|\]\(|data:|base64", GUIDE)
    assert set(re.findall(r"https?://[^\s`)]+", GUIDE)) == {
        "https://github.com/777Timo/assist-butler"
    }


def test_marks():
    """Everything but the title is between the marks."""
    assert GUIDE.count(BEGIN) == GUIDE.count(END) == 1
    assert re.fullmatch(r"# [^\n]+\n\n", GUIDE.split(BEGIN)[0])
    assert GUIDE.split(END)[1] == "\n"


def test_labels_exist():
    """What the AI tells people to click has to be there."""
    path = ROOT / "custom_components/assist_butler/strings.json"
    options = json.loads(path.read_text(encoding="utf-8"))["options"]["step"]
    labels = set()
    for step in options.values():
        labels |= set(step.get("menu_options", {}).values())
        labels |= set(step.get("data", {}).values())
        for part in step.get("sections", {}).values():
            labels |= {part["name"], *part["data"].values()}
    table = GUIDE.split("## Step 3")[1].split("### Good hints")[0]
    rows = [row.split("|")[2:4] for row in table.splitlines() if row.startswith("| ")]
    names = {
        name for row in rows[1:] for name in re.findall(r"\*\*(.+?)\*\*", " ".join(row))
    }
    assert len(names) > 12
    assert names <= labels


def test_asks_first():
    """Whether help is wanted comes before everything the AI could do."""
    question = GUIDE.index("Would you like to do that now?")
    assert question < GUIDE.index("### Limits") < GUIDE.index("## Step 1")
