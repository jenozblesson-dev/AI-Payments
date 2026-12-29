"""A payment that comes back: core admin is told at once, and the reason goes into one of 7 kinds."""
import re

from app import core, own
from app import differences as d
from app import payments as p
from app.texts import say

CLOSED, NUMBER, NAME, CANNOT, CLIENT_SENT, DIED, NOT_SAID = KINDS = core.KINDS
DEATH = re.compile(r"\b(deceased|dece?a?sed|died|dead|death|passed away|estate|executors?|probate|late account holder|bereave\w*)\b", re.IGNORECASE)


def looks_like_a_death(text):
    """A fixed list of words. It works also when the AI is not running, and one hit is enough for the careful way."""
    return bool(DEATH.search(text))


class Returns:
    def __init__(self, tool):
        self.tool, self.database, self.record = tool, tool.database, tool.record

    def came_back(self, line, payment, now):
        """The other tool is told first. Telling it twice changes nothing."""
        kind = DIED if looks_like_a_death(line["text"]) else NOT_SAID
        number, source = payment["number"], payment["source"]
        if source == "Core admin":
            self.tool.core.came_back(number, now, kind)
        elif source == "Complaints agent":
            if kind == DIED:  # the complaints agent has no Client Care desk, so the task is made here, once for this bank line
                self.tool.core.task(now, "Client Care", payment["client_id"], say("look_first_after_a_death", now), line["line"])
            self.tool.complaints.tell(payment["item"], core.CAME_BACK, now)
        else:
            self.tool.core.task(now, "Payments", None, say("our_payment_came_back", now, payment=number), line["line"])
        ours_again = payment["kind"] in (own.TOP_UP, own.TAKE_BACK) and "The tool works out again what is missing"  # the difference says why it closes
        in_our_book = source != "Own"  # the money of our own payment has no pot to go back to, so it waits here
        waits_again = self.tool.money_in.facts_of_the_first(payment) if payment["kind"] == own.SENT_BACK else {}
        with self.database.change() as db:
            self.tool.payments.change(db, number, state=p.CAME_BACK, came_back_on=f"{now.date()}", reason=line["text"], return_kind=kind)
            self.record.add(db, now, "The bank's file", "Came back", number, payment["client_id"], text=line["text"], kind=kind)
            difference = self.tool.differences.open(db, now, d.CAME_BACK, line["account"], line["day"], 0, line["line"], number, owner=d.PAYMENTS if source == "Own" else None, **waits_again)
            self.tool.matching.never_arrived(db, payment, now)
            if in_our_book or ours_again:
                self.tool.differences.close(db, self.tool.differences._shape(dict(db.execute("SELECT * FROM differences WHERE number = ?", [difference]).fetchone())), now, ours_again or "Core admin has put the money back" if source == "Core admin" else "The complaints agent knows it")
            self.tool.matching._result(db, line, now, "Came back", f"{number} came back: {line['text'].lower() or 'no reason'}", line["day"] if ours_again else now.date() if in_our_book else None, payment=number, client_id=payment["client_id"], difference=difference)

    def paid_again(self, first, payment, when, now):
        """Our own payment that came back was paid with a new number, so its money does not wait any more."""
        with self.database.change() as db:
            db.execute("UPDATE bank_lines SET settled = ? WHERE payment = ? AND way = 'In' AND account = ? AND step = 'Came back' AND settled IS NULL", [f"{when.date()}", first["number"], first["from_account"]])
            for row in self.tool.differences.open_ones(kind=d.CAME_BACK, payment=first["number"]):
                self.tool.differences.close(db, row, now, f"Paid again with {payment['number']}")

    def not_said(self):
        """Payments that came back and still need a kind. Code never guesses one."""
        return self.tool.payments.all("state = ? AND return_kind = ? AND source != 'Own'", [p.CAME_BACK, NOT_SAID])

    def choose(self, number, kind, by, job, now):
        payment = self.tool.payments.get(number)
        if job != own.PM or not payment or payment["state"] != p.CAME_BACK or payment["return_kind"] != NOT_SAID:
            raise own.NotAllowed(say("already_done", now))
        if kind not in KINDS[:-1]:
            raise own.NotAllowed(say("no_reason_chosen", now))
        self.tool.core.return_reason(number, payment["client_id"], now, kind)
        with self.database.change() as db:
            self.tool.payments.change(db, number, return_kind=kind)
            self.record.add(db, now, by, f"Reason chosen: {kind}", number, payment["client_id"])
        self.tool.reader.decided(number, kind, by)

    def careful(self, number, now):
        """The AI read a possible death. The careful way is taken at once, without waiting for a person."""
        payment = self.tool.payments.get(number)
        if payment["return_kind"] != NOT_SAID:
            return
        self.tool.core.return_reason(number, payment["client_id"], now, DIED)
        with self.database.change() as db:
            self.tool.payments.change(db, number, return_kind=DIED)
            self.record.add(db, now, "The AI model", f"Reason: {DIED}", number, payment["client_id"])

