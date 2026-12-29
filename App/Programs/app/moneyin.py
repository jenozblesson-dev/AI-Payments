"""Money that comes in: booked alone when all 6 booking checks are true, otherwise a person decides with one of three choices."""
import re
from datetime import date

from app import differences as d
from app import own, sums
from app import payments as p
from app.alone import BOOK, BOOKING
from app.candidates import is_an_order
from app.core import FINE, NO_LIMIT_YET, NO_OPEN_ACCOUNT
from app.dates import in_words
from app.exact import money, pence, pounds
from app.names import is_client
from app.rules import value
from app.texts import say

CLIENT_ID = re.compile(r"\bFW\d{4}\b")
BOOK_IT, ASK, NOT_OURS = CHOICES = ("Book it for this client", "Ask the client", "Not ours")
NOT_RELEASED = (p.NEEDS_APPROVAL, *p.OPEN)


class MoneyIn:
    def __init__(self, tool):
        self.tool, self.database, self.record = tool, tool.database, tool.record
        # A booking that is decided, by a person or by the tool alone, until core admin's answer is saved. by is empty when the tool decided it
        self.database.make("CREATE TABLE IF NOT EXISTS bookings (line TEXT PRIMARY KEY, client_id TEXT, by TEXT)")

    # The 6 booking checks

    def client_named(self, line):
        """The one client whose ID is in the reference, letter for letter."""
        found = set(CLIENT_ID.findall(line["reference"]))
        client = self.tool.core.client(found.pop()) if len(found) == 1 else None
        return client["client_id"] if client else None

    def wrong(self, line, client_id):
        """Why it cannot be booked alone, in the order of the checks. An empty list means: book it."""
        core, day, found = self.tool.core, line["day"], []
        answer = self._answer(line, client_id)
        if answer.name == NO_OPEN_ACCOUNT:
            return [(1, say("no_open_account", day, client=client_id))]
        if not is_client(line["name"], core.names_of(client_id)):
            found.append((2, say("sender_not_client", day, client=client_id)))
        if answer.name != FINE:
            found.append((3, f"{answer.words}."))
        if self._same_again(line):
            found.append((4, say("same_sender_again", day)))
        if line["pence"] > pence(value("book_alone_up_to", day)):
            found.append((5, say("too_much_to_book_alone", day)))
        if not self.tool.alone.may(BOOK):
            found.append((6, say("booking_is_off", day, switch=BOOKING)))
        return found

    def _answer(self, line, client_id):
        """Core admin's rules. A question books nothing."""
        return self.tool.core.money_in_answer(client_id, line["pence"], line["day"], line["line"])

    def _same_again(self, line):
        first = self.tool.days.add_working_days(date.fromisoformat(line["day"]), -value("book_alone_same_days", line["day"]))
        return self.tool.matching.lines("way = 'In' AND account = ? AND sort_code = ? AND account_number = ? AND pence = ? AND day >= ? AND (day < ? OR day = ? AND line < ?)",
                                        [line["account"], line["sort_code"], line["account_number"], line["pence"], f"{first}", line["day"], line["day"], line["line"]])

    def place(self, line, now):
        client_id = self.client_named(line) if line["account"] == p.CLIENTS_MONEY else None
        wrong = self.wrong(line, client_id) if client_id else []
        if client_id and not wrong:
            self._decide_to_book(line, client_id)
            self._finish(self.line(line["line"]), now)
        else:
            self._to_a_person(line, client_id, wrong, now)

    def _to_a_person(self, line, client_id, wrong, now):
        waits = self._waits(line, client_id if wrong else None)
        with self.database.change() as db:
            db.execute("DELETE FROM bookings WHERE line = ?", [line["line"]])
            difference = self.tool.differences.open(db, now, d.CHECK_FAILED if client_id else d.UNKNOWN, line["account"], line["day"], 0, line["line"], checks=wrong, client=client_id, **waits)
            result = f"A person decides: {' '.join(why for _, why in wrong)}" if wrong else "A person decides: there is no client ID"
            self.tool.matching._result(db, line, now, "Difference", result, difference=difference)

    def _waits(self, line, client_id):
        """Marks money for which core admin has no limit yet. It waits as long as that takes, and is not sent back by itself."""
        return {"waits_for": NO_LIMIT_YET} if client_id and self._answer(line, client_id).name == NO_LIMIT_YET else {}

    # Booking. The decision is saved first. When the tool is closed after core admin took the message, the next look finishes it, whatever the checks and
    # the switches say by then. Otherwise a person could send back money that core admin has booked already

    def _decide_to_book(self, line, client_id, by=None):
        with self.database.change() as db:
            db.execute("INSERT INTO bookings VALUES (?, ?, ?)", [line["line"], client_id, by])

    def booking(self, line):
        rows = self.database.rows("SELECT * FROM bookings WHERE line = ?", [line["line"]])
        return rows[0] if rows else None

    def finish_bookings(self, now):
        for row in self.database.rows("SELECT line FROM bookings ORDER BY line"):
            self._finish(self.line(row["line"]), now)

    def _finish(self, line, now):
        """Gives the reason when core admin does not take it. Then the line waits for a person."""
        client_id, by = self.booking(line)["client_id"], self.booking(line)["by"]
        answer = self._book(line, client_id, now, by)
        if answer.name == FINE:
            return self.tool.reader.decided(line["first"], client_id, by) if by else None
        if not by:  # core admin's rules changed since the question
            return self._to_a_person(line, client_id, [(3, f"{answer.words}.")], now)
        if answer.name == NO_LIMIT_YET:  # now we know the client, so this money waits for the limit
            return self._again_to_a_person(line, now, by, f"{answer.words}. {say('waits_for_the_limit', now)}", client=client_id, checks=[(3, f"{answer.words}.")], waits_for=NO_LIMIT_YET)
        return self._again_to_a_person(line, now, by, say("core_does_not_take_it", now, why=answer.words))

    def _again_to_a_person(self, line, now, by, problem, **facts):
        difference = self.tool.differences.get(line["difference"])
        with self.database.change() as db:
            db.execute("DELETE FROM bookings WHERE line = ?", [line["line"]])
            if facts:
                self.tool.differences.change(db, difference, now, 0, by, difference["how"] or "", **facts)
        return problem

    def _book(self, line, client_id, now, by=None):
        """Core admin first. It takes each bank line only once, so a repeated step does nothing. Gives its answer. When a person booked it, the difference closes in the same step."""
        answer = self.tool.core.money_in(line["line"], client_id, line["pence"], line["day"], line["name"], now)
        if answer.name != FINE:
            return answer
        relief, waiting = self.tool.duties.relief_for(line, client_id), self.sent_back_payment(line)
        words = f", and {money(relief)} of tax relief expected" if relief else ""
        with self.database.change() as db:
            db.execute("DELETE FROM bookings WHERE line = ?", [line["line"]])
            self.tool.matching._result(db, line, now, "Booked", f"Booked {'by ' + by if by else 'alone'}: {client_id}{words}", now.date(), client_id=client_id, difference=line["difference"])
            self.tool.duties.expect_relief(db, line, client_id, relief)
            if not by:
                self.tool.alone.done(db, BOOK, now, f"Booked {pounds(line['pence'])} for {client_id}", line["line"], f"The bank line of {line['name']}, {line['reference']}", "All 6 booking checks")
            self.record.add(db, now, by or "The tool", "Money booked", line["line"], client_id, amount=money(line["pence"]))
            if waiting and waiting["state"] in NOT_RELEASED:
                self.tool.payments.change(db, waiting["number"], state=p.CANCELLED, list=None, why="The money was booked for a client.")
                self.tool.lists.left(db, waiting, now)
            if by:
                self.tool.differences.close(db, self.tool.differences.get(line["difference"]), now, f"Booked for {client_id}", by)
        return answer

    # A person decides

    def line(self, number):
        """The bank line. Money that we had sent back and that came back has the day and the reference with which it first arrived."""
        line = first = self.tool.matching.line(number)
        while first and first["payment"] and self._sends_back(first["payment"]):
            first = self.tool.matching.line(self._sends_back(first["payment"]))
        return line and line | {"first": first["line"], "day": first["day"], "reference": first["reference"]}

    def _sends_back(self, number):
        """The number of the bank line whose money this payment sends back. None for every other payment."""
        found = self.tool.own.sum_of(number)
        return found and found["line"]

    def facts_of_the_first(self, payment):
        """What we knew about the money before we sent it back."""
        before = self.tool.differences.get(self.line(self._sends_back(payment["number"]))["difference"])
        return {"sent_back": payment["number"]} | {name: before["facts"][name] for name in ("client", "checks", "waits_for") if name in before["facts"]}

    def open_lines(self):
        """[(difference, bank line)], the oldest first."""
        rows = [(row, self.line(row["line"])) for row in self.tool.differences.open_ones() if d.is_money_in(row)]
        return sorted(rows, key=lambda pair: (pair[1]["day"], pair[1]["line"]))

    def to_fill_in(self, line, found, suggested):
        """The client number that the page fills in, or "" when a person must type it. found is everybody whom code found, and suggested is the AI's answer.
        It is certain only when the AI names one client, and code found nobody else or the reference holds this client's ID, letter for letter."""
        if not suggested or len(suggested) != 1:
            return ""
        nobody_else = [row["client_id"] for row in found] == suggested
        return suggested[0] if nobody_else or not is_an_order(line) and self.client_named(line) == suggested[0] else ""

    def choices(self, line, difference):
        """What a person can do with it now. Core admin is asked again each time, because it can have a new limit, or its team leader can allow a pension payment."""
        if self.booking(line) or self._left(line):
            return []
        named = difference["facts"].get("client")
        answer = named and self._answer(line, named)
        found = [BOOK_IT] if not answer or answer.name in (FINE, NO_OPEN_ACCOUNT) else []  # without an open account, the number can be a typing mistake
        if not difference["facts"].get("waits_for") or answer.name not in (FINE, NO_LIMIT_YET):  # the client cannot help with a limit that nobody knows
            found.append(ASK)
        return found + ([] if self.waits_to_go_back(line) else [NOT_OURS])

    def decide(self, line_number, choice, client_id, by, job, now):
        line = self.line(line_number)
        difference = line and line["difference"] and self.tool.differences.get(line["difference"])
        if job != own.PM or choice not in CHOICES or not difference or difference["closed"] or not d.is_money_in(difference):
            raise own.NotAllowed(say("already_done", now))
        booking = self.booking(line)
        if booking:
            raise own.NotAllowed(say("booking_waits", now, client=booking["client_id"]))
        if self._left(line):
            raise own.NotAllowed(say("being_sent_back", now, payment=self.sent_back_payment(line)["number"]))
        client_id = client_id.strip().upper()
        if choice == BOOK_IT:
            self._book_by_person(line, client_id, by, now)
        elif choice == ASK:
            if ASK not in self.choices(line, difference):
                raise own.NotAllowed(say("client_cannot_help", now))
            self._ask(line, difference, client_id, by, now)
        else:
            self.send_back(line, now, by)
        if choice != BOOK_IT:
            self.tool.reader.decided(line["first"], None if choice == NOT_OURS else client_id, by)

    def _is_a_client(self, client_id, now):
        if not self.tool.core.client(client_id) or not self.tool.core.account(client_id):
            raise own.NotAllowed(say("type_the_client_number", now))

    def _book_by_person(self, line, client_id, by, now):
        self._is_a_client(client_id, now)
        if line["account"] != p.CLIENTS_MONEY:
            raise own.NotAllowed(say("core_does_not_take_it", now, why="it did not arrive in the clients' account"))
        self._decide_to_book(line, client_id, by)
        problem = self._finish(line, now)
        if problem:
            raise own.NotAllowed(problem)

    def _ask(self, line, difference, client_id, by, now):
        self._is_a_client(client_id, now)
        question = self.tool.explainer.draft_of(difference["number"]) or say("ask_the_client", now, amount=pounds(line["pence"]), day=in_words(date.fromisoformat(line["day"])), sender=line["name"], reference=line["reference"])
        self.tool.core.task(now, "Customer Services", client_id, question, line["line"])
        with self.database.change() as db:
            self.tool.differences.change(db, difference, now, 0, by, f"{ASK} {client_id}", asked=client_id)

    # Sending it back

    def sent_back_payment(self, line):
        """The last payment that should send this money back. The bank can have refused an earlier one."""
        rows = self.database.rows("SELECT payment FROM own_sums WHERE line = ? ORDER BY rowid DESC LIMIT 1", [line["line"]])
        return self.tool.payments.get(rows[0]["payment"]) if rows else None

    def waits_to_go_back(self, line):
        """It is prepared, and nobody has released it yet. So the money can still be booked."""
        back = self.sent_back_payment(line)
        return bool(back) and back["state"] in NOT_RELEASED

    def _left(self, line):
        """It was released. The money is gone, or the bank has not answered yet."""
        back = self.sent_back_payment(line)
        return bool(back) and back["state"] in (p.NO_ANSWER, p.SENT)

    def is_being_booked(self, payment):
        """The list with this payment is not released before core admin has answered."""
        line = payment["kind"] == own.SENT_BACK and self._sends_back(payment["number"])
        return bool(line and self.booking({"line": line}))

    def send_back(self, line, now, by="The tool"):
        """Only to the account that it came from, and only after an approval. After a payment that the bank refused, a new one has a new number."""
        if self.waits_to_go_back(line):
            return
        to = {part: line[part] for part in ("name", "sort_code", "account_number")}
        before = self.database.rows("SELECT COUNT(*) AS count FROM own_sums WHERE line = ?", [line["line"]])[0]["count"]
        with self.database.change() as db:
            number = self.tool.own.prepare(db, now, own.SENT_BACK, line["pence"], f"back {line['line']}" + (f", {before + 1}" if before else ""),
                                           [(f"{line['name']}, {line['reference']}, arrived on {line['day']}", line["pence"])], to, line["account"], line={"number": line["line"]} | to)
            self.record.add(db, now, by, "Prepared to send it back", line["line"], payment=number)

    def send_back_old(self, now):
        """Money that nobody recognised for many working days. Not the money of a client that waits for a limit, and never a second time: only a person tries it again."""
        for difference, line in self.open_lines():
            due = sums.send_back_on(date.fromisoformat(line["day"]), self.tool.days)
            if due and due <= now.date() and not difference["facts"].get("waits_for") and not difference["facts"].get("sent_back") and not self.sent_back_payment(line):
                self.send_back(line, now)

    def went_back(self, payment, when, now):
        """The payment left the bank, so the money does not wait any more."""
        line = self.tool.matching.line(self.tool.own.sum_of(payment["number"])["line"])
        difference = self.tool.differences.get(line["difference"])
        with self.database.change() as db:
            db.execute("UPDATE bank_lines SET settled = ? WHERE line = ?", [f"{when.date()}", line["line"]])
            if difference and not difference["closed"]:
                self.tool.differences.close(db, difference, now, f"Sent back with {payment['number']}")
