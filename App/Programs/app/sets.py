"""The files of the practice sets and of other sets. All have the same form: the same sheets, columns, wordings and kinds of questions.

A form that this program does not know stops the test. It is never passed over, because the case would then be tested without what is special about it.
"""
import re
from calendar import month_name
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.core import sheet
from app.texts import say

TESTS = Path(__file__).resolve().parent.parent / "tests"
NOON = datetime(2027, 1, 4, 12)
MONTHS = "|".join(month_name[1:])
AMOUNT, DAY, CLIENT = r"\d[\d,]*(?:\.\d\d)?", rf"\d{{1,2}} (?:{MONTHS})(?: \d{{4}})?", r"FW\d{4}"
PENNIES, LONG_DAY = r"\d[\d,]*\.\d\d", rf"\d{{1,2}} (?:{MONTHS}) \d{{4}}"

# "What is special" about a payment. The names in the brackets are the parts that the test uses
WORDINGS = {
    "nothing to do": rf"|Exactly the limit|One penny above the limit|The same person twice|The client gets {PENNIES}(?:\. The amount before tax counts)?|The missing part of W\d+|From the complaints agent",
    "usable from": rf"The bank account can be used from (?P<day>{DAY})",
    "another digit": r"One digit of the account is not the one in core admin",
    "on hold": r"Core admin says On hold",
    "twice": r"It arrives twice with the same number",
    "there already": r"[A-Z]+-?\d+ is there already, with another number",
    "a second one": rf"A second one of (?P<amount>{PENNIES}) is there too",
    "in the pot": rf"Money going out holds (?P<amount>{PENNIES}) for it",
    "two clients": rf"Core admin holds the same account for (?P<client>{CLIENT})",
    "cancelled": r"The team leader cancels it at (?P<time>\d\d:\d\d), before the release",
    "no bank account": r"The account is closed, and we hold no bank account",
    "another account": r"To another account than the one that it came from",
}

WEEKDAY = "(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
SOME = rf"{AMOUNT}(?:, {AMOUNT})*(?: and {AMOUNT})?"
QUESTIONS = {
    "Tax date": rf"Tax was taken in the tax month that ends on {LONG_DAY}\. By which day must HMRC have it\?",
    "Return date": rf"Money that nobody recognised arrived on {WEEKDAY} {LONG_DAY}\. On which day does the tool prepare to send it back\?",
    "Tax relief": rf"A client pays {AMOUNT} pounds into the pension\. How much tax relief do we claim\?",
    "List": rf"The last approval came on {WEEKDAY} {LONG_DAY} at \d\d:\d\d\. On which day's list is the payment\?",
    "Tax amount": rf"P-\d+ \(tax {AMOUNT}\) was sent on {DAY}(?:(?:, | and )P-\d+ \(tax {AMOUNT}\) on {DAY})*\. How much goes to HMRC for the tax month that ends on {DAY}\?",
    "Top-up": rf"The bank holds {AMOUNT} pounds too little for one difference and {AMOUNT} pounds too much for another\. How much does Fernhaven add\?"
              rf"|A top-up of {AMOUNT} pounds is there\. The open differences are {SOME} too much, and {SOME} too little\. How much goes back to Fernhaven\?",
    "Two payments": rf"Two withdrawals of {AMOUNT} and {AMOUNT} pounds of the same client, each with one approval, are on the list of one day\. What is the total that the rule looks at, and what happens\?",
}
CONFIRMED = {"BL-C-270105-07": "FW1019", "BL-C-270105-09": "FW1034"}  # what a person decided in the practice mornings


class NoTests(Exception):
    """The files are not there, or a cell has a form that this program does not know."""


@dataclass(frozen=True)
class Files:
    name: str  # practice, the first word of each file
    elsewhere: Path | None = None  # for sets that are kept in another folder

    @property
    def folder(self):
        return self.elsewhere or (TESTS if self.name == "practice" else TESTS / self.name)

    def file(self, kind):
        return f"{self.name}-{kind}.xlsx"

    def rows(self, kind, name):
        if not (self.folder / self.file(kind)).exists():
            raise NoTests(say("no_tests_folder", NOON))
        return sheet(self.folder / self.file(kind), name)

    def bank_file(self, account, day):
        return self.folder / "bank-files" / f"{account}-{day}.csv"

    def confirmed(self):
        """{bank line: client} that a person confirms after the matching."""
        return CONFIRMED if self.name == "practice" else {row["Bank line"]: row["Client ID"] for row in self.rows("mornings", "Confirmed by a person")}

    def differences(self):
        """The differences that are explained. None in the practice set: there, each one that is open is explained."""
        return None if self.name == "practice" else self.rows("mornings", "Explanations")

    def not_known(self, kind, name, column, item):
        return NoTests(say("test_cell_not_known", NOON, where=f"{self.file(kind)}, {name}, {column}, {item}"))


PRACTICE, WHOLE = Files("practice"), Files("whole")


def special(files, row):
    """(the name of the wording, its parts)"""
    for name, wording in WORDINGS.items():
        found = re.fullmatch(wording, row["What is special"] or "")
        if found:
            return name, found.groupdict()
    raise files.not_known("payments", "Payments", "What is special", row["ID"])


def question(files, row):
    if not re.fullmatch(QUESTIONS.get(row["Kind"], "(?!)"), row["Question"] or ""):
        raise files.not_known("sums", "Sums", "Question", row["ID"])
    return row["Kind"], row["Question"]
