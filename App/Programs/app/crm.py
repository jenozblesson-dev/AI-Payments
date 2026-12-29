"""A small stand-in for the CRM. It answers one search: the contacts of the last 30 days that name an amount or a similar name, at most 5."""
import json
import re
from datetime import date, timedelta

import openpyxl
from rapidfuzz import fuzz

from app.exact import money
from app.names import distinctive
from app.rules import PROJECT

HISTORY = PROJECT.parent / "Shared" / "Clients" / "client-history.xlsx"
NOTES = PROJECT / "data" / "practice-notes.json"
DAYS, MOST, SIMILAR = 30, 5, 88
FULL_NUMBER = re.compile(r"\b\d{8}\b")


class Crm:
    def __init__(self, notes=None):
        self.notes = _company_notes() if notes is None else notes

    def clues(self, day, amount, name):
        """The newest first. A full account number never leaves the CRM."""
        first, found = day - timedelta(days=DAYS), []
        for note in self.notes:
            if first <= date.fromisoformat(note["date"]) <= day and (_names_amount(note["text"], amount) or _names_somebody(note["text"], name)):
                found.append(note | {"text": FULL_NUMBER.sub("(number)", note["text"])})
        return sorted(found, key=lambda note: note["date"], reverse=True)[:MOST]


def _company_notes():
    book = openpyxl.load_workbook(HISTORY, read_only=True)
    rows = list(book["Contacts"].iter_rows(min_row=2, values_only=True))
    book.close()
    notes = [{"contact": row[0], "client_id": row[1], "date": f"{row[2].date()}", "how": row[3], "text": row[5] or ""} for row in rows if row[0]]
    return notes + json.loads(NOTES.read_text(encoding="utf-8"))["notes"]


def _names_amount(text, amount):
    return any(re.search(rf"(?<![\d.,]){re.escape(form)}(?![\d]|[.,]\d)", text) for form in {money(amount), money(amount).removesuffix(".00"), money(amount).replace(",", ""), money(amount).removesuffix(".00").replace(",", "")})


def _names_somebody(text, name):
    words = re.findall(r"[^\W\d_]{4,}", text.casefold())
    return any(fuzz.ratio(mine, word) >= SIMILAR for mine in distinctive(name) for word in words)
