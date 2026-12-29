"""The 7 payment checks. Code runs them when a payment arrives, when the list closes, at the release, and in the moment of sending."""
from dataclasses import dataclass
from datetime import date

from app import core, own
from app import payments as p
from app.dates import LISTED, in_words
from app.exact import money, pence
from app.payments import seal
from app.rules import in_words as in_figures
from app.rules import value
from app.texts import say

NAMES = ("Never sent before", "Core admin says Ready", "The approvals fit", "The amount fits", "The confirmed bank account", "The name check", "Nothing unusual")
NOT_ANY_MORE = (p.CAME_BACK, p.REFUSED, p.CANCELLED)  # for the unusual ones. Otherwise the next try looks like a second payment
SEND, DO_NOT_SEND = CHOICES = ("Send it", "Do not send it")
LAST = "9999-12-31"  # nothing was approved on a day to come, so an unknown one leaves nothing out
HOW = ("Customer Services called the client", "The bank confirmed it", "Only the spelling is different")
OK, WAITS, PERSON, BACK, STUCK, GONE = "ok", "waits", "a person decides", "back", "cannot be sent", "gone"


@dataclass
class Found:
    """What one check says. code names an unusual thing, so that a person's decision counts for this one only."""
    kind: str = OK
    why: str = ""
    code: str = ""
    until: str = None


class Checks:
    def __init__(self, database, payments, core_admin, complaints, payees, record, days=LISTED):
        self.days = days
        self.database, self.payments, self.core, self.complaints, self.payees, self.record = database, payments, core_admin, complaints, payees, record
        database.make("""CREATE TABLE IF NOT EXISTS decisions (row INTEGER PRIMARY KEY, payment TEXT, codes TEXT, why TEXT, choice TEXT, how TEXT, by TEXT, at TEXT)""")

    def decided(self, number):
        """The unusual things that a person explained, for this payment."""
        rows = self.database.rows("SELECT codes FROM decisions WHERE payment = ? AND choice = 'Send it'", [number])
        return {code for row in rows for code in row["codes"].split("|")}

    def open_question(self, payment, today):
        """The unusual thing that a person can decide now, or None. "Send it" is never offered when anything else is wrong."""
        found = self.run(payment, today)
        if payment["state"] != p.NEEDS or any(f.kind in (STUCK, BACK, GONE) for f in found):
            return None
        hits = [f for f in found if f.kind == PERSON]
        return Found(PERSON, " ".join(f.why for f in hits), "|".join(f.code for f in hits)) if hits else None

    def decide(self, number, choice, how, by, now):
        """A person explains the unusual thing, with fixed choices and no free text. It does not count as an approval."""
        payment = self.payments.get(number)
        question = payment and self.open_question(payment, now.date())
        if not question or choice not in CHOICES or (choice == SEND and how not in HOW):
            raise own.NotAllowed(say("not_here", now))
        how = how if choice == SEND else ""
        with self.database.change() as db:
            db.execute("INSERT INTO decisions (payment, codes, why, choice, how, by, at) VALUES (?, ?, ?, ?, ?, ?, ?)", [number, question.code, question.why, choice, how, by, f"{now:%Y-%m-%d %H:%M}"])
            self.record.add(db, now, by, choice, number, payment["client_id"], unusual=question.why, how_known=how)

    def refused_to_send(self, number):
        rows = self.database.rows("SELECT * FROM decisions WHERE payment = ? ORDER BY row DESC LIMIT 1", [number])
        return bool(rows) and rows[0]["choice"] == DO_NOT_SEND

    def decisions(self, number):
        return self.database.rows("SELECT * FROM decisions WHERE payment = ? ORDER BY row", [number])

    def run(self, payment, today):
        """The 7 results. Raises CoreAdminAway when core admin cannot be asked."""
        found = [self._never_sent(payment, today), self._says_ready(payment), self._approvals(payment, today), self._amount(payment, today),
                 self._bank_account(payment, today), self._name(payment, today), self._unusual(payment, today)]
        decided = self.decided(payment["number"])
        if self.refused_to_send(payment["number"]):
            found.append(Found(BACK, say("decided_not_to_send", today)))
        return [Found(OK, f"{f.why} {say('person_said_send', today)}") if f.kind == PERSON and set(f.code.split("|")) <= decided else f for f in found]

    def _never_sent(self, payment, today):
        return Found() if payment["state"] in p.OPEN + (p.NEEDS_APPROVAL,) else Found(GONE, say("sent_already", today), payment["state"])

    def _line(self, payment):
        if payment["source"] == "Core admin":
            return p.from_core(self.core.one(payment["number"]))
        return self.complaints.payment(payment["item"]) if payment["source"] == "Complaints agent" else None

    def _pays_again(self, payment):
        """Compensation that did not reach the client: the complaints agent knows the first payment as sent."""
        return payment["source"] == "Complaints agent" and payment["replaces"]

    def _says_ready(self, payment):
        if payment["source"] == "Own":
            self.core.book_is_right()  # only to know that core admin is there
            return Found()
        says = self._line(payment)["state"]
        return Found() if says == (core.SENT if self._pays_again(payment) else core.READY) else Found(GONE, "", {core.ON_HOLD: p.ON_HOLD}.get(says, p.CANCELLED))

    def _approvals(self, payment, today):
        if payment["source"] == "Own":
            missing = own.still_needed(payment)
            return Found(STUCK, say("approval_missing", today, jobs=" and the ".join(missing)), "approval") if missing else Found()
        if payment["source"] == "Core admin" and seal(self._line(payment)) != payment["seal"]:
            return Found(STUCK, say("changed_after_approval", today))
        jobs, people = [a["role"] for a in payment["approvals"]], {a["by"] for a in payment["approvals"]}
        if payment["source"] == "Complaints agent":
            return self._compensation(payment, jobs, people, today)
        may = value("approvers", payment["approved_at"] or today)
        first = [job for job in jobs if job in may["withdrawal, first"]]
        if payment["before_tax"] <= pence(value("second_approval_above", payment["asked_on"])):
            return Found() if first else Found(STUCK, say("first_approval_missing", today))
        if len(jobs) > 1 and len(people) < 2:
            return Found(STUCK, say("two_people_needed", today))
        if len(jobs) < 2:
            return Found(STUCK, say("second_approval_missing", today))
        return Found() if first and set(may["withdrawal, second"]) & set(jobs) else Found(STUCK, say("wrong_approvers", today))

    def _compensation(self, payment, jobs, people, today):
        """Document 13: who can offer money. A large amount needs all of its approvers."""
        day = payment["approved_at"] or today
        size = next((size for size, limit in (("small", "compensation_leader_up_to"), ("middle", "compensation_head_up_to")) if payment["amount"] <= pence(value(limit, day))), "large")
        may = set(value("approvers", day)[f"compensation, {size}"])
        fits = may & set(jobs) if size != "large" else may <= set(jobs) and len(people) >= len(may)
        return Found() if fits else Found(STUCK, say("compensation_approval_missing", today))

    def _amount(self, payment, today):
        if payment["amount"] <= 0:
            return Found(STUCK, say("amount_not_above_zero", today))
        if payment["source"] == "Core admin":
            held = self.core.held_for(payment["number"])
            if held != payment["amount"]:
                return Found(STUCK, say("amount_does_not_fit", today, held=money(held)))
        if payment["source"] == "Complaints agent" and self._line(payment)["amount"] != payment["amount"]\
                and (not self._pays_again(payment) or self.payments.get(payment["replaces"])["not_paid"] != payment["amount"]):
            return Found(STUCK, say("amount_not_the_complaint", today))
        return Found()

    def _bank_account(self, payment, today):
        if payment["source"] == "Own":  # a fixed payee. Money that is sent back was compared with its bank line when it was prepared
            fixed = [(row["sort_code"], row["account_number"]) for row in self.payees.all() if row["name"] == payment["name"]]
            return Found() if payment["kind"] == own.SENT_BACK or (payment["sort_code"], payment["account_number"]) in fixed else Found(STUCK, say("payee_changed", today))
        bank = self.core.bank_account(payment["client_id"])
        if not payment["account_number"]:
            return Found(BACK, say("no_bank_account", today))
        if not bank or (bank["sort_code"], bank["account_number"]) != (payment["sort_code"], payment["account_number"]):
            return Found(STUCK, say("other_account", today))
        if bank["usable_from"] > f"{today}":
            return Found(WAITS, say("account_usable_from", today, day=in_words(date.fromisoformat(bank["usable_from"]))), until=bank["usable_from"])
        return Found()

    def _name(self, payment, today):
        if payment["source"] == "Own" or not payment["account_number"]:
            return Found()
        answer = payment["name_check"]
        if answer is None:
            return Found(WAITS, say("name_not_checked_yet", today))
        if answer == "Not a match":
            return Found(BACK, say("name_no_match", today))
        return Found() if answer == "Match" else Found(PERSON, say("name_close" if answer == "Close match" else "name_cannot_check", today), f"name: {answer}")

    def _unusual(self, payment, today):
        if payment["source"] != "Core admin":
            return Found()
        reasons = [reason for reason in (self._same_again(payment, today), self._together(payment), self._two_clients(payment, today)) if reason]
        return Found(PERSON, " ".join(why for why, _ in reasons), "|".join(code for _, code in reasons)) if reasons else Found()

    def _near(self, payment, rule, where, values):
        """Other payments from core admin that were approved within a few working days of this one. The rule says how many."""
        day, days = date.fromisoformat(payment["approved_at"][:10]), value(rule, payment["approved_at"])
        rows = self.payments.all(f"source = 'Core admin' AND number != ? AND substr(approved_at, 1, 10) BETWEEN ? AND ? AND state NOT IN ({', '.join('?' * len(NOT_ANY_MORE))}) AND {where}",
                                 [payment["number"], f"{self.days.add_working_days(day, -days)}", f"{self.days.add_if_known(day, days) or LAST}", *NOT_ANY_MORE, *values])
        return rows

    def _same_again(self, payment, today):
        """The earlier one was looked at already, so only the later one waits."""
        same = [row for row in self._near(payment, "same_payment_days", "amount = ? AND sort_code = ? AND account_number = ?", [payment["amount"], payment["sort_code"], payment["account_number"]])
                if row["not_paid"] < row["amount"] and (row["round"], row["approved_at"], row["number"]) < (payment["round"], payment["approved_at"], payment["number"])]
        return same and (say("same_payment_again", today, payments=", ".join(row["number"] for row in same)), f"same: {','.join(row['number'] for row in same)}")

    def _together(self, payment):
        """Somebody could split a large amount to avoid the second approval."""
        rows = [payment, *self._near(payment, "split_days", "client_id = ?", [payment["client_id"]])]
        rows = [row for row in rows if row["not_paid"] < row["amount"]]  # nothing of the others reached the client
        total = sum(row["before_tax"] - row["not_paid"] for row in rows)
        if len(rows) < 2 or total <= pence(value("second_approval_above", payment["asked_on"])) or all(len(row["approvals"]) > 1 for row in rows):
            return None
        others = ", ".join(sorted(row["number"] for row in rows[1:]))
        why = say("split_payment", payment["approved_at"], payments=others, total=money(total), second_approval_above=in_figures("second_approval_above", payment["asked_on"]))
        return why, f"together: {others}"

    def _two_clients(self, payment, today):
        clients = self.core.holders(payment["sort_code"], payment["account_number"])
        return (say("account_of_two_clients", today, clients=" and ".join(clients)), f"two clients: {','.join(clients)}") if len(clients) > 1 else None


def outcome(found):
    """The state that follows from the 7 results: (state, why, until). The strictest one counts."""
    gone = next((f for f in found if f.kind == GONE), None)
    if gone:
        return gone.code, "", None
    for kind, state in ((STUCK, p.NEEDS), (BACK, p.BACK), (PERSON, p.NEEDS)):
        hits = [f for f in found if f.kind == kind]
        if hits:
            state = p.NEEDS_APPROVAL if hits[0].code == "approval" else state
            return state, " ".join(f.why for f in hits), None
    waits = [f for f in found if f.kind == WAITS]
    if waits:
        until = next((f.until for f in waits if f.until), None)
        return p.WAITS, " ".join(f.why for f in waits), until
    return p.READY, "", None
