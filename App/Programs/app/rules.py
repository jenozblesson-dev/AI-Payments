"""The rules of the company (rules.json) and the technical settings (settings.json).

Each rule has a list of values with a start date. A new value is added, and no old one is overwritten, so an old case keeps its rule.
All code asks value(): which value counted on this day?
"""
import json
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FILE = json.loads((PROJECT / "rules.json").read_text(encoding="utf-8"))
RULES, DOCUMENTS, VERSION = FILE["rules"], FILE["documents"], FILE["rules_version"]
SETTINGS = json.loads((PROJECT / "settings.json").read_text(encoding="utf-8"))


def on_day(entries, day):
    """The last entry that began on this day or before it. day is a date, a time, or the text of one."""
    return [entry for entry in sorted(entries, key=lambda entry: entry["from"] or "") if (entry["from"] or "") <= f"{day}"[:10]][-1]


def value(rule, day):
    return on_day(RULES[rule]["values"], day)["value"]


def in_words(rule, day):
    """As it stands in a text: an amount with a comma, or a time."""
    found = value(rule, day)
    return f"{found:,}" if isinstance(found, int) else found
