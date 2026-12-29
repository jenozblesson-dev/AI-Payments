"""Fernhaven's own payments, numbered from F-0001. Code prepares each one on the right day, and a person approves it here."""
import json

from app import payments as p
from app.exact import money, pence
from app.payments import seal
from app.rules import value
from app.texts import say

PM, HF = "Payments Manager", "Head of Finance"
CHARGES, TAX, COMPENSATION, TOP_UP, TAKE_BACK, SENT_BACK = "Charges to Fernhaven", "Tax for HMRC", "Compensation", "Top-up of clients' money", "Taking back a top-up", "Sent back to an unknown sender"
TO_PAY_AGAIN = (CHARGES, TAX)  # when the bank refused one, or it came back, a person prepares it again. For the others the tool or the page Money in does it
NOT_FINISHED = (p.NEEDS_APPROVAL, *p.OPEN, p.NO_ANSWER)
LARGE = "our own, large"  # in the rule "approvers"


class NotAllowed(Exception):
    pass


class NotThisPerson(Exception):
    """This person's job may not do this. It is an error of its own, because Python's PermissionError also comes when Windows refuses a file."""


def needed(payment):
    """The jobs that must approve. Above the limit of the day on which the tool prepared it, always both."""
    large = payment["amount"] > pence(value("own_second_approval_above", payment["asked_on"]))
    return set(value("approvers", payment["asked_on"])[LARGE if large else payment["kind"]])


def approved_by(payment):
    """The jobs whose approval counts for exactly this amount and this account. The Head of Finance also covers for the Payments Manager
    where one approval is enough."""
    counted = {a["role"]: a["by"] for a in payment["approvals"] if a["seal"] == seal(payment)}
    jobs = set(counted) if len(set(counted.values())) == len(counted) else set()
    return jobs | ({PM} if needed(payment) == {PM} and HF in jobs else set())


def still_needed(payment):
    return sorted(needed(payment) - approved_by(payment))


class OwnPayments:
    def __init__(self, database, payments, record, payees):
        self.database, self.payments, self.record, self.payees = database, payments, record, payees
        database.make("CREATE TABLE IF NOT EXISTS own_sums (payment TEXT PRIMARY KEY, reason TEXT UNIQUE, steps TEXT, due TEXT, line TEXT)",
                      # One next try for each number. The same is noted for refused charges that are in the payment of the next month
                      "CREATE TABLE IF NOT EXISTS next_payments (payment TEXT PRIMARY KEY, next TEXT)")

    def prepare(self, db, now, kind, amount, reason, steps=(), to=None, from_account=p.CLIENTS_MONEY, due=None, line=None, replaces=None):
        """reason says why it exists, such as "tax until 2027-01-05". The same reason never makes a second payment.
        steps are the lines of the sum: [(what, pence)]. to is a fixed payee, or for money sent back the account that it came from."""
        if db.execute("SELECT 1 FROM own_sums WHERE reason = ?", [reason]).fetchone():
            return None
        if kind == SENT_BACK and (to["sort_code"], to["account_number"]) != (line["sort_code"], line["account_number"]):
            raise NotAllowed(say("only_where_it_came_from", now))
        number = f"F-{db.execute(p.OWN_COUNT).fetchone()[0] + 1:04}"
        self.payments.add({"number": number, "source": "Own", "kind": kind, "item": reason, "client_id": None, "client": "", "from_account": from_account, "amount": amount,
                           "before_tax": amount, "tax": 0, "same_day": 0, "approvals": [], "asked_on": f"{now.date()}", "state": p.NEEDS_APPROVAL, "replaces": replaces} | to, now, db)
        db.execute("INSERT INTO own_sums VALUES (?, ?, ?, ?, ?)", [number, reason, json.dumps(list(steps)), due and f"{due}", line and line["number"]])
        return number

    def sum_of(self, number):
        rows = self.database.rows("SELECT * FROM own_sums WHERE payment = ?", [number])
        return rows[0] | {"steps": json.loads(rows[0]["steps"])} if rows else None

    # A payment that the bank refused, or that came back

    def next_of(self, number):
        """The payment that has the money of this one. It has no number when nothing was left to pay."""
        return next(iter(self.database.rows("SELECT * FROM next_payments WHERE payment = ?", [number])), None)

    def can_prepare_again(self, payment):
        """The bank refused it, or its file showed that the full amount is back. So it can never go out as well."""
        return payment["source"] == "Own" and payment["kind"] in TO_PAY_AGAIN and payment["state"] in (p.REFUSED, p.CAME_BACK) and not self.next_of(payment["number"])

    def to_prepare_again(self):
        return [row for row in self.payments.all("source = 'Own' AND state IN (?, ?)", [p.REFUSED, p.CAME_BACK]) if self.can_prepare_again(row)]

    def prepare_again(self, number, by, job, now):
        """Gives the number of the new payment. A second click gives the same number."""
        payment, done = self.payments.get(number), self.next_of(number)
        if job != PM or not payment or not (done and done["next"] or self.can_prepare_again(payment)):
            raise NotAllowed(say("not_here", now))
        if done:
            return done["next"]
        to = self.payees.get("hmrc" if payment["kind"] == TAX else "fernhaven" if payment["from_account"] == p.CLIENTS_MONEY else "clients")
        words = "Refused by the bank" if payment["state"] == p.REFUSED else "Came back"
        with self.database.change() as db:
            new = self.prepare(db, now, payment["kind"], payment["amount"], f"again {number}", [(f"{words}: {number}", payment["amount"])], to, payment["from_account"], due=self.sum_of(number)["due"], replaces=number)
            self.goes_with(db, number, new)
            self.record.add(db, now, by, "Prepared again", number, payment=new)
        return new

    @staticmethod
    def goes_with(db, number, new):
        db.execute("INSERT INTO next_payments VALUES (?, ?)", [number, new])

    def money_of(self, payment):
        """The earlier payment whose money this one pays: one that came back, or one that did not arrive. None means that the money is still in core admin's pot,
        because a payment that the bank refused never left."""
        while payment["replaces"]:
            payment = self.payments.get(payment["replaces"])
            if payment["state"] != p.REFUSED:
                return payment
        return None

    def approve(self, number, desk_name, job, now):
        payment = self.payments.get(number)
        if not payment or payment["source"] != "Own" or payment["state"] != p.NEEDS_APPROVAL or job not in (PM, HF):
            raise NotAllowed(say("cannot_approve", now))
        if job not in still_needed(payment) and not (job == HF and needed(payment) == {PM}):
            raise NotAllowed(say("approval_not_needed", now))
        approvals = payment["approvals"] + [{"by": desk_name, "role": job, "at": f"{now:%Y-%m-%d %H:%M}", "seal": seal(payment)}]
        with self.database.change() as db:
            self.payments.change(db, number, round=self.payments.round_now(), approvals=json.dumps(approvals), approved_at=approvals[-1]["at"])
            self.record.add(db, now, desk_name, "Approved", number, amount=money(payment["amount"]))
        return self.payments.get(number)
