"""The skills must work on any machine, so nothing local may end up in them."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
LOCAL = {
    "home folder": r"/Users/\w+|/home/\w+|C:\\Users\\\w+",
    "e-mail address": r"[\w.+-]+@[\w-]+\.(?:com|net|org|de)\b",
}
# Code and references may name printers to match presets or explain a tool; instructions may not.
PRINTER = r"\b(?:P1S|P2S|P1P|X1C|X1 Carbon|A1 mini|MK4S?|Ender|Voron|Kobra)\b"


def _texts(*suffixes):
    for path in (ROOT / "skills").rglob("*"):
        if path.suffix in suffixes and ".egg-info" not in str(path):
            yield path.relative_to(ROOT), path.read_text(encoding="utf-8")


def test_no_personal_paths_or_addresses():
    found = [
        (str(path), what, match)
        for path, text in _texts(".md", ".py", ".json", ".html", ".toml")
        for what, pattern in LOCAL.items()
        for match in re.findall(pattern, text)
    ]
    assert found == []


def test_instructions_do_not_assume_a_printer():
    skills = [(path, text) for path, text in _texts(".md") if path.name == "SKILL.md"]
    assert len(skills) == 3
    assert [(str(path), match) for path, text in skills for match in re.findall(PRINTER, text)] == []
