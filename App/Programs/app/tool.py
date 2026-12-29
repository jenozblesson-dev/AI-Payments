"""The whole tool without its pages: the parts, and the jobs that run by the clock."""
import threading
from datetime import date, datetime, time, timedelta

from app import core, own
from app import payments as p
from app.alone import Alone
from app.balance import Balance
from app.checks import OK, Checks, outcome
from app.complaints import ComplaintsAgent
from app.core import CoreAdmin, CoreAdminAway
from app.database import Database
from app.dates import LISTED, at, days_between
from app.differences import Differences
from app.duties import Duties
from app.exchange import Exchange
from app.explainer import Explainer
from app.joinings import Joinings
from app.library import Library
from app.lists import Lists
from app.matching import Matching
from app.moneyin import MoneyIn
from app.own import OwnPayments
from app.payees import Payees
from app.payments import Payments
from app.reader import Reader
from app.record import CODE, Record
from app.returns import Returns
from app.rules import SETTINGS
from app.stops import Stops
from app.texts import say
from app.working_days import WorkingDays

FIRST_DAY = date(2027, 1, 4)
FIRST_HOUR, NOT_YET = time(8), "not yet"
LAST_DAY = date(2027, 2, 26)  # core admin has practice prices until then
BUSY_TIMES = ("bank_file_time", "matching_time", "list_closes", "head_finance_told", "list_released_by", "core_admin_file_time")


def busy_moments(first, last):
    """The moments between two times at which this tool or the bank has something to do."""
    moments = [at(day, clock) for day in days_between(first.date(), last.date()) if LISTED.may_be_working_day(day) for clock in BUSY_TIMES]
    return [moment for moment in moments if first < moment < last]


class Tool:
    def __init__(self, folder, clock=None, laptop=None, core_admin=None, complaints=None, library=None, model=None, crm=None):
        """clock is a clock that can be moved, for the test copy and the tests. laptop is the clock of this computer, for the real data: there it is
        always 4 January 2027, with the laptop's time, and a new round begins when the laptop has a new date."""
        folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()  # one job or one click at a time
        self.folder, self.laptop, self.now = folder, laptop, clock or self._real_time
        self.database = Database(folder / "payments.sqlite")
        self.database.make("CREATE TABLE IF NOT EXISTS jobs (day TEXT, job TEXT, PRIMARY KEY (day, job))", "CREATE TABLE IF NOT EXISTS rounds (laptop_date TEXT PRIMARY KEY)")
        self.joinings = Joinings(self.database, folder)
        self.core = core_admin or self.joinings.open("core_admin", lambda: CoreAdmin(folder / "core-admin-stand-in.sqlite"))
        self.complaints = complaints or self.joinings.open("complaints_agent", lambda: ComplaintsAgent(folder / "complaints-stand-in.sqlite"))
        self.library = library or Library()
        self.exchange = Exchange(folder / "bank-exchange")
        self.record = Record(self.database)
        self.stops = Stops(self.database, self.record)
        self.days = WorkingDays(self.database, self.record, lambda: self.now())
        self.payees = Payees(self.database, self.record)
        self.payments = Payments(self.database, self.core, self.record, lambda: self.round)
        self.own = OwnPayments(self.database, self.payments, self.record, self.payees)
        self.checks = Checks(self.database, self.payments, self.core, self.complaints, self.payees, self.record, self.days)
        self.alone, self.first_day = Alone(self.database, self.record, self.days), FIRST_DAY
        self.differences, self.balance = Differences(self), Balance(self)
        self.money_in, self.duties, self.returns = MoneyIn(self), Duties(self), Returns(self)
        self.reader, self.explainer = Reader(self, model, crm), Explainer(self)
        self.lists = Lists(self)
        self.matching = Matching(self)

    def _real_time(self):
        return datetime.combine(FIRST_DAY, max(self.laptop().time().replace(second=0, microsecond=0), FIRST_HOUR))

    def passed(self, now):
        """For counting minutes. In the real data the time on the pages starts again each morning, so it cannot be used for that."""
        return self.laptop() if self.laptop else now

    @property
    def round(self):
        """The first, second, third date on which this tool ran in the real data. In the test copy there is only one."""
        return max(self.database.rows("SELECT COUNT(*) AS count FROM rounds")[0]["count"], 1)

    @property
    def any_hour(self):
        """The practice function, only with the real data. The test copy has a clock that can be moved instead."""
        return bool(self.laptop) and SETTINGS["practice_functions"] == "on"

    def next_round(self, now):
        """A new list on the same date, for the practice function only."""
        with self.database.change() as db:
            db.execute("INSERT INTO rounds VALUES (?)", [f"{self.laptop().date()} list {self.round + 1:03}"])

    def _new_date(self, now):
        """Only a later date counts. What was not released on the date before goes on the new list."""
        today, known = f"{self.laptop().date()}", self.database.rows("SELECT MAX(laptop_date) AS last FROM rounds")[0]["last"]
        if known and today <= known:
            return
        with self.database.change() as db:
            db.execute("INSERT INTO rounds VALUES (?)", [today])
        for found in self.lists.still_closed_from_before():
            self.lists.not_released(found, now)

    def run(self, now=None):
        """Does everything that is due, in the order of the clock. Safe to repeat: each step is saved before the next one starts."""
        with self.lock:
            self._run(now or self.now())

    def _run(self, now):
        if self.laptop:
            self._new_date(now)
        done = {(row["day"], row["job"]) for row in self.database.rows("SELECT * FROM jobs")}
        due = sorted((when, name, day, job) for day in self.days.working_days(FIRST_DAY, now.date()) for name, when, job in self._jobs(day) if when <= now and (f"{day}", name) not in done)
        for when, name, day, job in due:
            self._moment(when)
            try:
                if job(day, when) == NOT_YET:
                    break
            except CoreAdminAway:  # the next look tries it again
                break
            with self.database.change() as db:
                db.execute("INSERT OR IGNORE INTO jobs VALUES (?, ?)", [f"{day}", name])
        self._moment(now)

    def _jobs(self, day):
        """Each job is safe to repeat, because the tool may be closed before it is noted as done."""
        again = f", date {self.round}" if self.round > 1 else ""
        return [("the morning", at(day, "matching_time"), self._morning),
                (f"close the list{again}", at(day, "list_closes"), self._close_the_list),
                (f"the bank's last time{again}", at(day, "list_released_by"), lambda day, when: None if self.any_hour else self.lists.not_released(self.lists.of_day(day), when)),
                # Core admin will write this file (change P7). It is the net amount for the fund managers
                ("net amount for the fund managers", at(day, "core_admin_file_time"), lambda day, when: self.exchange.fund_net(day, self.core.fund_net(day)))]

    def _morning(self, day, when):
        """After the matching, or without it when the bank's file is late."""
        if day > FIRST_DAY:
            self.duties.prepare(when)
            self.money_in.send_back_old(when)

    def _close_the_list(self, day, when):
        """Waits a moment for the bank's answer to a name check, so that a payment is not left out only because the tool was opened late."""
        limit = f"{self.passed(self.now()) - timedelta(minutes=SETTINGS['minutes_for_a_name_check'])}"
        if any(row["asked_at"] > limit for row in self.payments.all("state = ? AND name_check IS NULL AND asked_at IS NOT NULL", [p.WAITS]) if self.lists.belongs(row, day)):
            return NOT_YET
        self.lists.close(day, when)

    def _moment(self, now):
        """What the tool does all the time."""
        self.core.play(now)
        self.complaints.play(now)
        self.exchange.write_time(now)
        self.lists.write_files(now)
        try:
            self.lists.read_answers(now)
            self.money_in.finish_bookings(now)
            if SETTINGS["practice_functions"] == "on":
                self.matching.money_of_today(now)
            self.matching.work(now)
            self.look_again(now)
        except CoreAdminAway:  # nothing is sent, and everything is tried again with the next look
            pass

    def look_again(self, now):
        """Takes new payments, reads the bank's name checks, and runs the 7 checks for every payment that is not sent yet."""
        self.payments.take_new(now)
        self.payments.take_compensation(self.complaints.ready_for_payments(), now)
        for payment in self.payments.all(f"state IN ({', '.join('?' * (len(p.OPEN) + 1))})", [*p.OPEN, p.NEEDS_APPROVAL]):
            self._look_at(payment, now)

    def _look_at(self, payment, now):
        if payment["source"] != "Own" and payment["account_number"] and not payment["name_check"]:
            answer = self.exchange.name_answer(payment["number"])
            if answer:
                with self.database.change() as db:
                    self.payments.change(db, payment["number"], name_check=answer)
                    self.record.add(db, now, "The bank", f"Name check: {answer}", payment["number"], payment["client_id"])
                payment["name_check"] = answer
            else:
                self.exchange.ask_name(payment["number"], payment["name"], payment["sort_code"], payment["account_number"])
                if not payment["asked_at"]:
                    with self.database.change() as db:
                        self.payments.change(db, payment["number"], asked_at=f"{self.passed(now)}")
        found = self.checks.run(payment, now.date())
        state, why, until = outcome(found)
        if state == p.READY and payment["list"]:
            state = p.IN_LIST
        if (state, why, until) == (payment["state"], payment["why"], payment["waits_until"]):
            return
        with self.database.change() as db:
            self.payments.change(db, payment["number"], state=state, why=why, waits_until=until, list=payment["list"] if state == p.IN_LIST else None)
            self.record.add(db, now, CODE, f"Checked: {state}", payment["number"], payment["client_id"], failed=[f"{n}. {f.why}" for n, f in enumerate(found, 1) if f.kind != OK and f.why])
            if state != p.IN_LIST:
                self.lists.left(db, payment, now)
        if state == p.BACK:
            self.core.task(now, "Customer Services", payment["client_id"], say("payment_needs_service", now, payment=payment["number"], why=why), payment["number"])

    def never_paid(self, payment):
        """No payment to this bank account before, in this tool or in the bank lines of 2026."""
        account = [payment["sort_code"], payment["account_number"]]
        return not self.payments.all("sort_code = ? AND account_number = ? AND state = ? AND number != ?", [*account, p.SENT, payment["number"]]) and not self.matching.paid_in_2026(*account)

    # What the other tools are told. Telling them twice changes nothing

    def tell_sent(self, payment, when):
        if payment["source"] == "Core admin":
            self.core.sent(payment["number"], when)
        elif payment["source"] == "Complaints agent":
            self.complaints.tell(payment["item"], core.SENT, when)
        elif self.own.money_of(payment):  # core admin was told already, with an earlier number
            self.returns.paid_again(self.own.money_of(payment), payment, when, self.now())
        elif payment["kind"] in (own.CHARGES, own.TAX):
            amount = payment["amount"] * (1 if payment["from_account"] == p.CLIENTS_MONEY else -1)
            self.core.moved("charges" if payment["kind"] == own.CHARGES else "tax", amount, when, payment["kind"], payment["number"])
        elif payment["kind"] == own.SENT_BACK:
            self.money_in.went_back(payment, when, self.now())

    def tell_refused(self, payment, when, text):
        if payment["source"] == "Core admin":
            self.core.refused(payment["number"], when, text)
        elif payment["source"] == "Complaints agent":
            self.complaints.tell(payment["item"], core.REFUSED, when)
