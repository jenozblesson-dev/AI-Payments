"""The fixed payees: our own two accounts, HMRC and the fund managers. A change counts only after two people agreed."""
import csv
import re
from pathlib import Path

from app.texts import say

FILE = Path(__file__).resolve().parent.parent / "data" / "fixed-payees.csv"
JOBS = ("Payments Manager", "Head of Finance")
SORT_CODE, ACCOUNT = re.compile(r"ZZ-\d\d-\d\d"), re.compile(r"\d{8}")


class NotAChange(Exception):
    pass


class Payees:
    def __init__(self, database, record):
        self.database, self.record = database, record
        database.make("CREATE TABLE IF NOT EXISTS payees (what TEXT PRIMARY KEY, name TEXT, sort_code TEXT, account_number TEXT, confirmed_by TEXT)",
                      "CREATE TABLE IF NOT EXISTS payee_changes (what TEXT PRIMARY KEY, sort_code TEXT, account_number TEXT, by TEXT, job TEXT, at TEXT)")
        if not database.rows("SELECT 1 FROM payees LIMIT 1"):
            with open(FILE, newline="", encoding="utf-8") as opened, database.change() as db:
                for row in csv.DictReader(opened):
                    db.execute("INSERT INTO payees VALUES (?, ?, ?, ?, 'At set-up')", [row["What it is"], row["Name"], row["Sort code"], row["Account number"]])

    def get(self, what):
        row = self.database.rows("SELECT name, sort_code, account_number FROM payees WHERE what = ?", [what])
        return row[0]

    def all(self):
        return self.database.rows("SELECT * FROM payees ORDER BY rowid")

    def changes(self):
        return self.database.rows("SELECT * FROM payee_changes")

    def ask_change(self, what, sort_code, account_number, by, job, now):
        """One person enters the new number after a call to a number that we already hold. The old one stays in use."""
        if job not in JOBS or not self.database.rows("SELECT 1 FROM payees WHERE what = ?", [what]) or not SORT_CODE.fullmatch(sort_code) or not ACCOUNT.fullmatch(account_number):
            raise NotAChange(say("sort_code_form", now))
        with self.database.change() as db:
            db.execute("INSERT OR REPLACE INTO payee_changes VALUES (?, ?, ?, ?, ?, ?)", [what, sort_code, account_number, by, job, f"{now:%Y-%m-%d %H:%M}"])
            self.record.add(db, now, by, "New number entered for a fixed payee", what, ending=account_number[-4:])

    def agree(self, what, by, job, now):
        """The other one of the two agrees, and only now it counts."""
        change = next((row for row in self.changes() if row["what"] == what), None)
        if not change or job not in JOBS or job == change["job"] or by == change["by"]:
            raise NotAChange(say("other_person_agrees", now))
        with self.database.change() as db:
            db.execute("UPDATE payees SET sort_code = ?, account_number = ?, confirmed_by = ? WHERE what = ?", [change["sort_code"], change["account_number"], f"{change['by']}, {by}", what])
            db.execute("DELETE FROM payee_changes WHERE what = ?", [what])
            self.record.add(db, now, by, "New number of a fixed payee counts now", what, ending=change["account_number"][-4:])

    def give_up(self, what, by, now):
        with self.database.change() as db:
            db.execute("DELETE FROM payee_changes WHERE what = ?", [what])
            self.record.add(db, now, by, "New number of a fixed payee not used", what)
