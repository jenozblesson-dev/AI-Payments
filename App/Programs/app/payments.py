"""The payments of this tool. Each one is taken once from core admin's list, with its approvals, and is never deleted."""
import hashlib
import json

from app.exact import pence
from app.record import CODE

READY, WAITS, NEEDS, BACK = "Ready", "Waits until a date", "Needs Payments", "Back to Customer Services"
ON_HOLD, IN_LIST, NO_ANSWER, SENT = "On hold", "In today's list", "At the bank, no answer yet", "Sent"
CAME_BACK, REFUSED, CANCELLED, NEEDS_APPROVAL = "Came back", "Refused by the bank", "Cancelled", "Needs an approval"
OPEN = (READY, WAITS, NEEDS, BACK, ON_HOLD, IN_LIST)  # not sent yet, and may still change
CLIENTS_MONEY, FERNHAVEN = "Clients' money", "Fernhaven's payments account"
OWN_COUNT = "SELECT COUNT(*) FROM payments WHERE number LIKE 'F-%'"
FIELDS = ("number", "replaces", "source", "kind", "item", "client_id", "client", "from_account", "name", "sort_code", "account_number", "amount", "before_tax", "tax",
          "same_day", "asked_on", "approvals", "approved_at", "state", "why", "waits_until", "seal", "round")


def seal(row):
    """A fingerprint of what was approved. When one digit changes, it is not the same any more."""
    return hashlib.sha256("|".join(f"{row[part]}" for part in ("number", "amount", "before_tax", "name", "sort_code", "account_number")).encode()).hexdigest()


def for_the_client(payment):
    """The word that a client may see for a payment, the same as in core admin. A stop never changes it, so nobody can read a stop from it.
    For a cancelled payment there is no word here: the tool that cancelled it knows if a new payment follows, or if the request has ended."""
    return {SENT: "Paid", CAME_BACK: "Came back", REFUSED: "Came back", CANCELLED: None}.get(payment["state"], "Approved")


def from_core(line):
    """A line of core admin's list with the names and the pence of this tool. A field that is not used here is left out by itself."""
    return line | {"account_number": line["full_number"], "amount": pence(line["for_client"]), "before_tax": pence(line["before_tax"]), "tax": pence(line["tax"]), "same_day": int(line["same_day"]),
                   "approvals": [{"by": given["who"], "role": given["role"], "at": given["at"]} for given in line["approvals"]]}


class Payments:
    def __init__(self, database, core, record, round_now=lambda: 1):
        self.database, self.core, self.record, self.round_now = database, core, record, round_now
        database.make("""CREATE TABLE IF NOT EXISTS payments (number TEXT PRIMARY KEY, replaces TEXT, source TEXT, kind TEXT, item TEXT, client_id TEXT, client TEXT, from_account TEXT,
            name TEXT, sort_code TEXT, account_number TEXT, amount INTEGER, before_tax INTEGER, tax INTEGER, same_day INTEGER, asked_on TEXT, approvals TEXT, approved_at TEXT, state TEXT, why TEXT,
            waits_until TEXT, seal TEXT, name_check TEXT, list TEXT, sent_on TEXT, answered_at TEXT, reason TEXT, came_back_on TEXT, not_paid INTEGER DEFAULT 0, task_made INTEGER DEFAULT 0, asked_at TEXT, round INTEGER, return_kind TEXT)""")

    def take_new(self, now):
        """Takes each new line of the list ready-for-payments. A number that is on the list twice is one payment."""
        known, seen = {row["number"] for row in self.database.rows("SELECT number FROM payments")}, set()
        for line in map(from_core, self.core.ready_for_payments()):
            if line["number"] in seen:
                self._ignore(line, now)
            elif line["number"] not in known:
                self.add(line | {"source": "Core admin", "item": line["account"], "client": self.core.client(line["client_id"])["name"], "from_account": CLIENTS_MONEY}, now)
            seen.add(line["number"])

    def take_compensation(self, lines, now):
        """Approved compensation of the complaints agent. It is paid from Fernhaven's own account to the client's confirmed bank account."""
        known = {row["item"] for row in self.database.rows("SELECT item FROM payments WHERE source = 'Complaints agent'")}
        for line in lines:
            if line["complaint"] in known:
                continue
            bank = self.core.bank_account(line["client_id"]) or {"name": "", "sort_code": "", "account_number": ""}
            with self.database.change() as db:
                number = f"F-{db.execute(OWN_COUNT).fetchone()[0] + 1:04}"
                self.add({"number": number, "source": "Complaints agent", "kind": "Compensation", "item": line["complaint"], "client_id": line["client_id"],
                          "client": self.core.client(line["client_id"])["name"], "from_account": FERNHAVEN, "amount": line["amount"], "before_tax": line["amount"], "tax": 0, "same_day": 0,
                          "asked_on": line["approvals"][-1]["at"][:10] if line["approvals"] else f"{now.date()}", "approvals": line["approvals"], "state": READY} | {part: bank[part] for part in ("name", "sort_code", "account_number")}, now, db)

    def pay_again(self, db, payment, missing, now):
        """Compensation, or a part of it, that did not reach the client. The approvals of the complaints agent still count."""
        self.add(payment | {"number": f"F-{db.execute(OWN_COUNT).fetchone()[0] + 1:04}", "replaces": payment["number"], "amount": missing, "before_tax": missing, "state": READY}, now, db)

    def _ignore(self, line, now):
        if not self.record.entries(line["number"], "Ignored, this number was already here"):
            with self.database.change() as db:
                self.record.add(db, now, CODE, "Ignored, this number was already here", line["number"], line["client_id"])

    def add(self, row, now, db=None):
        approvals = row["approvals"]
        early = self.round_now() > 1 and approvals and approvals[-1]["at"] > f"{now:%Y-%m-%d %H:%M}"  # approved later in the day than now, so it was on an earlier date of the laptop
        row = row | {"round": self.round_now() - (1 if early else 0), "approvals": json.dumps(approvals), "approved_at": approvals[-1]["at"] if approvals else None, "why": "", "waits_until": None, "seal": seal(row)}
        if db is None:
            with self.database.change() as db:
                return self._insert(db, row, approvals, now)
        return self._insert(db, row, approvals, now)

    def _insert(self, db, row, approvals, now):
        db.execute(f"INSERT INTO payments ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})", [row.get(field) for field in FIELDS])
        self.record.add(db, now, CODE, "Payment arrived", row["number"], row["client_id"], kind=row["kind"], pence=row["amount"], approvals=[f"{a['by']}, {a['role']}, {a['at']}" for a in approvals])

    def _shape(self, row):
        return row | {"approvals": json.loads(row["approvals"])}

    def get(self, number):
        rows = self.database.rows("SELECT * FROM payments WHERE number = ?", [number])
        return self._shape(rows[0]) if rows else None

    def all(self, where="1", values=()):
        return [self._shape(row) for row in self.database.rows(f"SELECT * FROM payments WHERE {where} ORDER BY number", values)]

    def change(self, db, number, **parts):
        db.execute(f"UPDATE payments SET {', '.join(f'{name} = ?' for name in parts)} WHERE number = ?", [*parts.values(), number])
