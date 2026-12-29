"""One list for each working day: it closes at one time, a person releases it before the bank closes, and it goes to the bank once."""
import hashlib
from datetime import date, datetime, timedelta

from app import payments as p
from app.alone import LIST
from app.checks import OK, outcome
from app.core import CoreAdminAway
from app.dates import add_working_days, at, in_words, next_working_day, when_in_words
from app.exact import pounds
from app.exchange import plain
from app.own import HF, PM, TAKE_BACK, TOP_UP, NotThisPerson
from app.record import CODE
from app.rules import SETTINGS, value
from app.texts import say

CLOSED, EMPTY, RELEASED, ANSWERED, NOT_RELEASED = "Closed", "Nothing to send", "Released", "Answered", "Not released in time"
IN_THE_FILE = {p.CLIENTS_MONEY: "CLIENTS", p.FERNHAVEN: "FERNHAVEN"}
CHECKS = ("The list is closed, and every payment passes its 7 checks", "The accounts hold enough money", "The bank's last file was matched", "Sending is not stopped",
          "Core admin's money book adds up", "The company documents have not changed")


class CannotRelease(Exception):
    """The message is shown to the person."""


def day_of_list(approved_at):
    """The list on which a payment is: approved before the list closes, today, otherwise the next working day."""
    day = approved_at.date()
    same_day = add_working_days(add_working_days(day, 1), -1) == day and approved_at < at(day, "list_closes")
    return day if same_day else next_working_day(day)


def fingerprint(rows):
    return hashlib.sha256("|".join(sorted(f"{row['number']} {row['seal']}" for row in rows)).encode()).hexdigest()[:16]


class Lists:
    def __init__(self, tool):
        self.tool, self.database, self.payments, self.record = tool, tool.database, tool.payments, tool.record
        self.database.make("""CREATE TABLE IF NOT EXISTS lists (number TEXT PRIMARY KEY, day TEXT, state TEXT, closed_at TEXT, opened_at TEXT, opened_by TEXT, released_by TEXT,
            released_at TEXT, count INTEGER, total INTEGER, file_written INTEGER DEFAULT 0, changed TEXT DEFAULT '', without_file INTEGER DEFAULT 0, round INTEGER, waiting_since TEXT)""",
                           "CREATE TABLE IF NOT EXISTS taken_off (list TEXT, payment TEXT, PRIMARY KEY (list, payment))")

    def get(self, number):
        return next(iter(self.database.rows("SELECT * FROM lists WHERE number = ?", [number])), None)

    def of_day(self, day):
        """The list of now. In the real data each new date of the laptop has its own."""
        rows = self.database.rows("SELECT * FROM lists WHERE day = ? AND round = ? AND number NOT LIKE '%-T%'", [f"{day}", self.tool.round])
        return rows[0] if rows else None

    def still_closed_from_before(self):
        return self.database.rows("SELECT * FROM lists WHERE state = ? AND round < ?", [CLOSED, self.tool.round])

    def belongs(self, payment, day):
        """The last approval came before the list closed, or on an earlier date of the laptop."""
        return payment["approved_at"] and (payment["approved_at"] < f"{at(day, 'list_closes'):%Y-%m-%d %H:%M}" or payment["round"] < self.tool.round)

    def all(self):
        return self.database.rows("SELECT * FROM lists ORDER BY day DESC, round DESC, number DESC")

    def on(self, number):
        """Same-day payments first."""
        return sorted(self.payments.all("list = ?", [number]), key=lambda row: (not row["same_day"], row["number"][0] == "F", row["number"]))

    def off(self, number):
        return [self.payments.get(row["payment"]) for row in self.database.rows("SELECT payment FROM taken_off WHERE list = ?", [number])]

    # Closing, and the time after it

    def too_late(self, now):
        return now >= at(now.date(), "list_released_by") and not self.tool.any_hour

    def close_now(self, by, now):
        """The practice function: the Payments Manager closes a list at any hour, also a second one on the same day."""
        found = self.of_day(now.date())
        if found and found["state"] == CLOSED:
            raise CannotRelease(say("list_changed", now))
        if not self.payments.all("state = ? AND list IS NULL", [p.READY]):
            raise CannotRelease(say("nothing_to_close", now))
        with self.database.change() as db:
            self.record.add(db, now, by, "Closed a list now (practice)", "")
        self.tool.next_round(now)
        self.close(now.date(), now, now)

    def close(self, day, now, closes=None):
        if self.of_day(day):
            return
        before = len(self.database.rows("SELECT 1 FROM lists WHERE day = ? AND number NOT LIKE '%-T%'", [f"{day}"]))
        number, closes = f"L-{day:%y%m%d}" + (f"-{before + 1}" if before else ""), closes or at(day, "list_closes")
        rows = [row for row in self.payments.all("state = ? AND list IS NULL", [p.READY]) if self.belongs(row, day)]
        with self.database.change() as db:
            db.execute("INSERT INTO lists (number, day, state, closed_at, count, total, round) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       [number, f"{day}", CLOSED if rows else EMPTY, f"{closes:%Y-%m-%d %H:%M}", len(rows), sum(row["amount"] for row in rows), self.tool.round])
            for row in rows:
                self.payments.change(db, row["number"], state=p.IN_LIST, list=number)
            if rows:
                self.tool.alone.suggest(db, LIST, now, f"Send {len(rows)} payment{'' if len(rows) == 1 else 's'}, {pounds(sum(row['amount'] for row in rows))}", number, f"The payments that passed all checks by {closes:%H:%M}")
            self.record.add(db, now, CODE, "List closed", number, payments=[row["number"] for row in rows], pence=sum(row["amount"] for row in rows))

    def not_released(self, found, now):
        """After the bank's last time, the payments go with the list of the next working day."""
        if not found or found["state"] != CLOSED:
            return
        rows = self.on(found["number"])
        for row in rows:
            if row["same_day"]:
                self.tool.core.task(now, "Customer Services", row["client_id"], say("same_day_not_sent", now, payment=row["number"]), row["number"])
        with self.database.change() as db:
            db.execute("UPDATE lists SET state = ? WHERE number = ?", [NOT_RELEASED, found["number"]])
            for row in rows:
                self.payments.change(db, row["number"], state=p.READY, list=None)
            self.tool.alone.decided(db, LIST, found["number"], "Not used", "Nobody", now, found["opened_at"])
            self.record.add(db, now, CODE, "List not released in time", found["number"], payments=[row["number"] for row in rows])

    def left(self, db, payment, now):
        """A payment on a closed list is not ready any more. The words are the same for a stop, a cancelled payment and everything else."""
        if payment["list"]:
            db.execute("UPDATE lists SET changed = ? WHERE number = ?", [f"{now:%Y-%m-%d %H:%M}", payment["list"]])
            self.record.add(db, now, CODE, "A payment left the list", payment["list"], payment=payment["number"])

    def take_off(self, number, by, now):
        payment = self.payments.get(number)
        found = payment and payment["list"] and self.get(payment["list"])
        if not found or found["state"] != CLOSED:
            raise CannotRelease(say("list_changed", now))
        with self.database.change() as db:
            self.payments.change(db, number, state=p.READY, list=None)
            db.execute("INSERT INTO taken_off VALUES (?, ?)", [found["number"], number])
            self.record.add(db, now, by, "Taken off the list", number, payment["client_id"], list=found["number"])

    def put_back(self, number, by, now):
        found = self.of_day(now.date())
        payment = self.payments.get(number)
        if not found or found["state"] != CLOSED or not payment or payment["state"] != p.READY or number not in [row["number"] for row in self.off(found["number"])]:
            raise CannotRelease(say("list_changed", now))
        with self.database.change() as db:
            self.payments.change(db, number, state=p.IN_LIST, list=found["number"])
            db.execute("DELETE FROM taken_off WHERE payment = ?", [number])
            self.record.add(db, now, by, "Put back on the list", number, payment["client_id"], list=found["number"])

    def opened(self, number, by, now):
        """When the person first saw the list. Tool 8 compares it with the time of the release."""
        with self.database.change() as db:
            if db.execute("UPDATE lists SET opened_at = ?, opened_by = ? WHERE number = ? AND opened_at IS NULL", [f"{now:%Y-%m-%d %H:%M}", by, number]).rowcount:
                self.record.add(db, now, by, "List opened", number)

    # The release

    def release_checks(self, found, now, rows=None):
        """The 6 results: [(what, true or not, why not)]."""
        rows, core, day = self.on(found["number"]) if rows is None else rows, self.tool.core, date.fromisoformat(found["day"])
        try:
            wrong = [row["number"] for row in rows if self.tool.money_in.is_being_booked(row) or outcome([f for f in self.tool.checks.run(row, now.date()) if f.kind != OK])[0] != p.READY]
            book, core_stopped, away = core.book_is_right(), core.sending_stopped(), ""
        except CoreAdminAway:
            wrong, book, core_stopped, away = [], False, True, say("core_away", now)
        stop, missing = self.tool.stops.now(), self.tool.matching.missing_files(day)
        short = [] if away else [name for name in IN_THE_FILE if not self.tool.matching.holds_enough(name, rows, day)]
        file_words = say("file_missing", now, day=in_words(missing[0])) if missing else ""
        if self.once_without_file(missing, day):
            file_words += f" {say('once_without_file', now)}"
        documents = [say("document_changed", now, document=number, version=version) for number, version in self.tool.library.changed()]
        return [(CHECKS[0], bool(rows) and not wrong and not away, away or (say("look_again_at", now, payments=", ".join(wrong)) if wrong else "" if rows else say("nothing_on_the_list", now))),
                (CHECKS[1], not short and not away, away or (say("not_enough_money", now, accounts=" and ".join(short)) if short else "")),
                (CHECKS[2], not missing, file_words),
                (CHECKS[3], not stop and not core_stopped, away or (say("sending_stopped", now, when=when_in_words(datetime.fromisoformat(stop["at"])), reasons="") if stop else say("core_stopped", now) if core_stopped else "")),
                (CHECKS[4], book, away or ("" if book else say("book_not_right", now))),
                (CHECKS[5], not documents, " ".join(documents))]

    @staticmethod
    def once_without_file(missing, day):
        """The bank's file is late, but not for so many days that nobody can release any more."""
        return 0 < len(missing) <= value("days_without_file", day)

    def may_release(self, job, found, now):
        """The Payments Manager. Later in the day also the Head of Finance, when nobody has released it."""
        first, second = value("released_by", now)
        return job == first or (job == second and now >= at(date.fromisoformat(found["day"]), "head_finance_told"))

    def release(self, number, seen, by, job, now, without_file=False):
        """One click by a named person: send these now. seen is the fingerprint of the list as it was on the page."""
        self.tool.run(now)  # nothing is older than this click
        found = self.get(number)
        if not found or not self.may_release(job, found, now):
            raise NotThisPerson
        if found["state"] in (RELEASED, ANSWERED):
            raise CannotRelease(say("already_done", now))
        if found["state"] != CLOSED or f"{now.date()}" != found["day"] or self.too_late(now):
            raise CannotRelease(say("not_sent_in_time", now))
        rows = self.on(number)
        if fingerprint(rows) != seen:
            raise CannotRelease(say("list_changed", now))
        checks = self.release_checks(found, now, rows)
        one_day_without = without_file and job == PM and self.once_without_file(self.tool.matching.missing_files(now.date()), now.date())
        wrong = [why for name, right, why in checks if not right and not (name == CHECKS[2] and one_day_without)]
        if wrong:
            raise CannotRelease(" ".join(wrong))
        self._send(number, rows, by, now, one_day_without)

    def release_top_up(self, number, by, job, now):
        """While all sending is stopped, only Fernhaven's own money can still go into the clients' account. The Head of Finance releases it alone."""
        payment = self.payments.get(number)
        if job != HF:
            raise NotThisPerson
        if not payment or payment["kind"] != TOP_UP or payment["state"] not in (p.READY, p.IN_LIST) or not self.tool.stops.now():
            raise CannotRelease(say("list_changed", now))
        if not self.tool.days.working_days(now.date(), now.date()):
            raise CannotRelease(say("working_day_question" if self.tool.days.question() else "no_working_day", now))
        name = f"L-{now:%y%m%d}-T{number[-4:]}"
        with self.database.change() as db:
            db.execute("INSERT INTO lists (number, day, state, closed_at, count, total, round) VALUES (?, ?, ?, ?, 1, ?, ?)",
                       [name, f"{now.date()}", CLOSED, f"{now:%Y-%m-%d %H:%M}", payment["amount"], self.tool.round])
        self._send(name, [payment], by, now, False)

    def _send(self, number, rows, by, now, without_file):
        """Saves first, then writes the one file. Core admin is asked one last time for each payment."""
        going = [row for row in rows if row["source"] != "Core admin" or self.tool.core.released(row["number"], now)]
        found = self.get(number)
        with self.database.change() as db:
            state = db.execute("SELECT state FROM lists WHERE number = ?", [number]).fetchone()[0]
            if state != CLOSED:
                raise CannotRelease(say("already_done", now))
            for row in rows:
                if row in going:
                    self.payments.change(db, row["number"], state=p.NO_ANSWER, list=number, sent_on=f"{now.date()}")
                else:
                    self.payments.change(db, row["number"], state=p.READY, list=None)  # the next look finds the right state
                    self.left(db, row | {"list": number}, now)
            db.execute("UPDATE lists SET state = ?, released_by = ?, released_at = ?, count = ?, total = ?, without_file = ?, waiting_since = ? WHERE number = ?",
                       [RELEASED if going else EMPTY, by, f"{now:%Y-%m-%d %H:%M}", len(going), sum(row["amount"] for row in going), without_file, f"{self.tool.passed(now)}", number])
            changed = found["count"] != len(going) or found["total"] != sum(row["amount"] for row in going)
            self.tool.alone.decided(db, LIST, number, f"Changed: {len(going)} payments" if changed else "Taken", by, now, found["opened_at"])
            self.record.add(db, now, by, "List released", number, payments=[row["number"] for row in going], amount=pounds(sum(row["amount"] for row in going)), without_the_bank_file=without_file)
        self.write_files(now)

    def write_files(self, now):
        """Also after the tool was closed between the two steps. The file has the number of the list, so there is never a second one."""
        for found in self.database.rows("SELECT * FROM lists WHERE state = ? AND file_written = 0", [RELEASED]):
            rows = self.on(found["number"])
            self.tool.exchange.send_list(found["number"], [(found["number"], row["number"], IN_THE_FILE[row["from_account"]], plain(row["amount"]), row["name"], row["sort_code"],
                                                            row["account_number"], f"FERNHAVEN {row['number']}") for row in rows])
            with self.database.change() as db:
                db.execute("UPDATE lists SET file_written = 1 WHERE number = ?", [found["number"]])
                self.record.add(db, now, CODE, "File for the bank written", found["number"])

    # The bank's answer

    def read_answers(self, now):
        for found in self.database.rows("SELECT * FROM lists WHERE state = ?", [RELEASED]):
            for answer in self.tool.exchange.answers(found["number"]):
                payment = self.payments.get(answer["Payment"])
                if payment and payment["state"] == p.NO_ANSWER and payment["list"] == found["number"] and not payment["answered_at"]:
                    self.answered(payment, answer, datetime.fromisoformat(answer["At"]), now)
            if not any(row["state"] == p.NO_ANSWER for row in self.on(found["number"])):
                with self.database.change() as db:
                    db.execute("UPDATE lists SET state = ? WHERE number = ?", [ANSWERED, found["number"]])

    def answered(self, payment, answer, when, now):
        if answer["Answer"] == "Accepted":
            return self.was_sent(payment, when, now)
        if "ALREADY" in answer["Reason"]:  # the bank has it from before. Its next file shows the line
            with self.database.change() as db:
                self.payments.change(db, payment["number"], why=say("bank_has_it_already", now), answered_at=answer["At"])
            return None
        self.tool.tell_refused(payment, when, answer["Reason"])
        with self.database.change() as db:
            self.payments.change(db, payment["number"], state=p.REFUSED, reason=answer["Reason"], answered_at=answer["At"], sent_on=None)
            self.record.add(db, now, "The bank", "Refused", payment["number"], payment["client_id"], text=answer["Reason"])
        if payment["kind"] in (TOP_UP, TAKE_BACK):  # it does not count as added, so the tool prepares it again
            self.tool.balance.top_up(now)

    def was_sent(self, payment, when, now, source="The bank"):
        """Tells the tool that the payment belongs to first. Telling it twice changes nothing there."""
        self.tool.tell_sent(payment, when)
        with self.database.change() as db:
            self.payments.change(db, payment["number"], state=p.SENT, sent_on=f"{when.date()}", answered_at=f"{when:%Y-%m-%d %H:%M}", why="")
            self.record.add(db, now, source, "Accepted, so it is sent", payment["number"], payment["client_id"])

    def send_again(self, number, by, now):
        """The bank never answered, and its next file shows that the money did not leave. Hollis Grant puts it on a new list with the same number."""
        payment = self.payments.get(number)
        if payment["state"] != p.NO_ANSWER or self.tool.matching.lines("payment = ?", [number]):
            raise CannotRelease(say("already_done", now))
        with self.database.change() as db:
            self.payments.change(db, number, state=p.READY, list=None, sent_on=None, answered_at=None, why="")
            self.record.add(db, now, by, "Goes on a new list with the same number", number, payment["client_id"], list_before=payment["list"])

    def without_answer(self, now):
        """Payments that the bank has not answered for some minutes."""
        limit = f"{self.tool.passed(now) - timedelta(minutes=SETTINGS['minutes_for_an_answer'])}"
        return [row for row in self.payments.all("state = ?", [p.NO_ANSWER]) if self.get(row["list"])["waiting_since"] <= limit]
