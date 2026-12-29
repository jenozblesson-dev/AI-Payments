"""The 11 kinds of difference. Each one has an owner and a time limit, and stays open until a bank line, a correction or a named person closes it.

effect is what the difference explains of the gap: bank less our record, in pence. Below zero, the bank holds too little.
"""
import json
from datetime import date

from app import own
from app.alone import STOP
from app.exact import money
from app.record import CODE
from app.rules import value
from app.texts import say

NOT_THERE_YET, NOT_OURS, OTHER_AMOUNT, OTHER_ACCOUNT, TWICE, CAME_BACK, UNKNOWN, CHECK_FAILED, FUNDS, BANK_CHARGE, UNEXPLAINED = range(1, 12)
WORDS = {
    NOT_THERE_YET: "We sent it, the bank does not show it yet",
    NOT_OURS: "The bank shows a payment that we did not send",
    OTHER_AMOUNT: "The amount is not the same",
    OTHER_ACCOUNT: "The money went to another bank account",
    TWICE: "The bank paid it twice",
    CAME_BACK: "It came back",
    UNKNOWN: "Money in, and we do not know from whom",
    CHECK_FAILED: "Money in, the client is known, but a booking check failed",
    FUNDS: "The fund managers paid too much or too little",
    BANK_CHARGE: "The bank took a charge or paid interest on clients' money",
    UNEXPLAINED: "All lines are placed, and the balance is still wrong",
}
STOPS = (NOT_OURS, OTHER_ACCOUNT, UNEXPLAINED)
PAYMENTS, SERVICE, BOTH = "Payments", "Customer Services", "Payments and the Head of Compliance"
OWNER = {CAME_BACK: SERVICE, UNEXPLAINED: BOTH}
MONEY_IN = (UNKNOWN, CHECK_FAILED)
# What a person can choose, and who. Everything else closes with a bank line
REST, AGAIN, FERNHAVEN_FIRST, STAYS, NEW_LIST = ("Core admin pays the rest to the client", "Core admin pays the client again", "Fernhaven pays the client first",
                                                 "Fernhaven's money stays for good", "Put it on a new list")
# The same for a payment that is not in core admin's book: compensation and our own payments
REST_BY_US, AGAIN_BY_US = "Prepare a payment for the rest", "Prepare the payment again"


def is_money_in(difference):
    """A person decides on the page Money in. Also for money that we had sent back, and that came back again."""
    return difference["kind"] in MONEY_IN or bool(difference["facts"].get("sent_back"))


class Differences:
    def __init__(self, tool):
        self.tool, self.database, self.record = tool, tool.database, tool.record
        self.database.make("""CREATE TABLE IF NOT EXISTS differences (number TEXT PRIMARY KEY, kind INTEGER, line TEXT, payment TEXT, account TEXT, day TEXT, effect INTEGER, owner TEXT,
            opened TEXT, due TEXT, closed TEXT, how TEXT, closed_by TEXT, written_off INTEGER DEFAULT 0, facts TEXT)""")

    def _shape(self, row):
        return row | {"facts": json.loads(row["facts"]), "due": row["due"] or self._due(row["opened"], row["day"])}

    def _due(self, opened, day):
        """When a missing bank line must be there. None when that day is not known yet: then it is worked out again with each look."""
        found = self.tool.days.add_if_known(date.fromisoformat(opened), value("not_at_bank_yet", day))
        return found and f"{found}"

    def get(self, number):
        return next((self._shape(row) for row in self.database.rows("SELECT * FROM differences WHERE number = ?", [number])), None)

    def all(self, where="1", values=()):
        return [self._shape(row) for row in self.database.rows(f"SELECT * FROM differences WHERE {where} ORDER BY number", values)]

    def open_ones(self, **fits):
        return self.all(" AND ".join(["closed IS NULL", *(f"{name} = ?" for name in fits)]), list(fits.values()))

    def open(self, db, now, kind, account, day, effect, line=None, payment=None, why="", owner=None, **facts):
        """why is the sentence for the stop. owner is given only when it is not the usual one of this kind. Kinds 2, 4 and 11 stop all sending in the same step."""
        number = f"D-{db.execute('SELECT COUNT(*) FROM differences').fetchone()[0] + 1:04}"
        due = self._due(f"{now.date()}", day) if kind == NOT_THERE_YET else f"{now.date()}"
        db.execute("INSERT INTO differences (number, kind, line, payment, account, day, effect, owner, opened, due, facts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   [number, kind, line, payment, account, f"{day}", effect, owner or OWNER.get(kind, PAYMENTS), f"{now.date()}", due, json.dumps(facts)])
        self.record.add(db, now, CODE, f"Difference kind {kind}: {WORDS[kind]}", number, line=line, payment=payment, effect=money(effect))
        if kind in STOPS and self.tool.alone.may(STOP):
            self.tool.stops.stop(db, now, CODE, why)
            self.tool.alone.done(db, STOP, now, "Stopped all sending", number, why, f"Difference of kind {kind}")
        return number

    def change(self, db, difference, now, effect, by=CODE, how="", close=False, written_off=0, **facts):
        """When nothing is left to explain and nobody waits any more, it closes."""
        db.execute("UPDATE differences SET effect = ?, facts = ?, written_off = written_off + ?, closed = ?, how = ?, closed_by = ? WHERE number = ?",
                   [effect, json.dumps(difference["facts"] | facts), written_off, f"{now.date()}" if close else None, how, by if close else None, difference["number"]])
        self.record.add(db, now, by, "Difference closed" if close else "Difference changed", difference["number"], how=how, effect=money(effect))

    def close(self, db, difference, now, how, by=CODE, **more):
        self.change(db, difference, now, 0, by, how, close=True, **more)

    def old(self, today):
        """Open for so long that the Head of Compliance sees them."""
        return [row for row in self.open_ones() if self._longer_than("difference_to_head", row, today)]

    def _longer_than(self, rule, row, today):
        return len(self.tool.days.working_days(date.fromisoformat(row["opened"]), today)) - 1 > value(rule, row["opened"])

    # What a person decides

    def choices(self, difference, job, today):
        """{choice: the words that say what follows}. An empty answer means that a bank line closes it."""
        kind, effect, facts, found = difference["kind"], difference["effect"], difference["facts"], {}
        if difference["closed"]:
            return found
        if job == own.PM and kind == NOT_THERE_YET and facts.get("no_answer") and difference["due"] and f"{today}" >= difference["due"]:
            found[NEW_LIST] = say("choice_new_list", today)
        by_core_admin = (difference["payment"] or "")[:1] == "P"
        if job == own.PM and kind == OTHER_AMOUNT and effect > 0:
            found[REST if by_core_admin else REST_BY_US] = say("choice_rest" if by_core_admin else "choice_rest_by_us", today, amount=money(effect))
        if job == own.PM and kind == OTHER_ACCOUNT and facts.get("back"):
            found[AGAIN if by_core_admin else AGAIN_BY_US] = say("choice_again" if by_core_admin else "choice_again_by_us", today)
        if job == own.HF and kind == OTHER_ACCOUNT and not facts.get("back") and not facts.get("client_paid") and self._longer_than("wrong_account_waits", difference, today):
            found[FERNHAVEN_FIRST if by_core_admin else AGAIN_BY_US] = say("choice_fernhaven_first" if by_core_admin else "choice_again_by_us", today)
        if job == own.HF and kind in (NOT_OURS, OTHER_AMOUNT, OTHER_ACCOUNT, TWICE, FUNDS, BANK_CHARGE) and effect < 0:
            found[STAYS] = say("choice_stays", today, amount=money(-effect))
        return found

    def decide(self, number, choice, by, job, now):
        difference = self.get(number)
        if not difference or choice not in self.choices(difference, job, now.date()):
            raise own.NotAllowed(say("not_here", now))
        effect, payment = difference["effect"], difference["payment"]
        if choice == STAYS and self.tool.balance.top_up_there(now.date()) < -effect:
            raise own.NotAllowed(say("top_up_first", now))
        missing = 0
        if choice in (REST, REST_BY_US, AGAIN, AGAIN_BY_US, FERNHAVEN_FIRST):
            missing = effect if choice in (REST, REST_BY_US) else self.tool.payments.get(payment)["amount"]
        if missing and payment[0] == "P":  # the client did not get this money, so it waits in "Money going out" again
            self.tool.core.not_paid(payment, missing, number, now)
        if choice == NEW_LIST:
            self.tool.lists.send_again(payment, by, now)
        with self.database.change() as db:
            if missing:
                self.tool.payments.change(db, payment, not_paid=missing)
                if payment[0] != "P":
                    self._prepare_again(db, difference, missing, now)
            if missing and choice in (FERNHAVEN_FIRST, AGAIN_BY_US) and not difference["facts"].get("back"):
                self.change(db, difference, now, effect - missing, by, choice, client_paid=True)
            else:
                self.close(db, difference, now, choice, by, written_off=-effect if choice == STAYS else 0)
        self.tool.balance.top_up(now)

    def _prepare_again(self, db, difference, missing, now):
        """Compensation and our own payments are not in core admin's book, so this tool prepares the new payment itself. A top-up needs none:
        the tool works out by itself what is still missing."""
        payment, reason = self.tool.payments.get(difference["payment"]), f"again {difference['number']}"
        for other in self.open_ones(payment=payment["number"]):  # the same money, seen from our other account
            if other["number"] != difference["number"] and other["kind"] in (NOT_THERE_YET, OTHER_AMOUNT):
                self.close(db, other, now, f"Closed with {difference['number']}")
        if payment["source"] == "Complaints agent":
            self.tool.payments.pay_again(db, payment, missing, now)
        elif payment["kind"] not in (own.TOP_UP, own.TAKE_BACK):
            before = self.tool.own.sum_of(payment["number"])
            line = before["line"]
            to = {part: payment[part] for part in ("name", "sort_code", "account_number")}
            self.tool.own.prepare(db, now, payment["kind"], missing, reason, [(f"Not paid with {payment['number']}", missing)], to, payment["from_account"], due=before["due"],
                                  line=line and {"number": line} | to, replaces=payment["number"])
