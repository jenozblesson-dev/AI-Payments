"""A small stand-in for the core admin system. It gives and takes what the link to core admin would.

It gives: accounts, clients' bank accounts, the list ready-for-payments, four pots of money, the net amount for the fund managers.
It takes: Sent, Refused by the bank, Came back, and money that came in. It is a file of its own, so the payments tool never looks inside.
"""
import json
from collections import namedtuple
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

from app.database import Database
from app.dates import add_working_days, in_words
from app.exact import from_sheet, pence

PROJECTS = Path(__file__).resolve().parent.parent.parent
STARTING = PROJECTS / "Shared" / "Clients" / "starting-accounts.xlsx"
CLIENTS = PROJECTS / "Shared" / "Clients" / "client-records.xlsx"
MORE_CLIENTS = PROJECTS / "Shared" / "Clients" / "extra-clients.xlsx"
DAYS = Path(__file__).resolve().parent.parent / "data" / "practice-days.json"
OPENING_DAY = "2026-12-31"
WITHDRAWAL, MISSING_PART = "Withdrawal", "Missing part of a withdrawal"
# Why a payment came back. The payments tool sorts the reason, core admin acts on it
KINDS = ("Account closed", "Number wrong", "Name does not match", "Account cannot take it", "Client sent it back", "Client may have died", "Not said")
READY, ON_HOLD, CANCELLED, SENT, REFUSED, CAME_BACK = "Ready", "On hold", "Cancelled", "Sent", "Refused by the bank", "Came back"
# The rules of core admin itself: a new bank account waits some working days, and
# the rules for money that comes in: documents 05, 06 and 09. Pounds
SMALLEST_SINGLE = {"Personal Pension": 1000, "Stocks and Shares ISA": 500, "Investment Account": 0}
SMALLEST_MONTHLY = {"Personal Pension": 50, "Stocks and Shares ISA": 25, "Investment Account": 0}
NEW_ACCOUNT_WAITS, RELIEF_PART = 3, 4
SMALLEST_FIRST_INVESTMENT = 1000
YEARLY = {"2026-04-06": {"Stocks and Shares ISA": 20000, "Personal Pension": 60000}}  # by the first day of the tax year. The next one is not known yet
PENSION_AFTER_TAKING_MONEY = 10000  # in each tax year. It has no end date
# Core admin's answer to money that came in: FINE, or a reason with a name and words. It is never an error
FINE, NO_OPEN_ACCOUNT, TOO_SMALL, ISA_YEAR, PENSION_YEAR, NO_LIMIT_YET = "fine", "no_open_account", "below_smallest", "isa_year", "pension_year", "limit_not_known"
OTHER_BOOKING = "booked_already"  # its answer to "book this" when it has the bank line with another client or amount
Answer = namedtuple("Answer", ["name", "words"])
TABLES = (
    "CREATE TABLE IF NOT EXISTS accounts (number TEXT PRIMARY KEY, client_id TEXT, product TEXT, status TEXT, monthly INTEGER DEFAULT 0, took_money INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS clients (client_id TEXT PRIMARY KEY, name TEXT, type TEXT, product TEXT)",
    "CREATE TABLE IF NOT EXISTS people (client_id TEXT, role TEXT, name TEXT)",
    "CREATE TABLE IF NOT EXISTS bank_accounts (row INTEGER PRIMARY KEY, client_id TEXT, name TEXT, sort_code TEXT, account_number TEXT, state TEXT, confirmed_on TEXT, usable_from TEXT)",
    """CREATE TABLE IF NOT EXISTS ready (number TEXT PRIMARY KEY, replaces TEXT, kind TEXT, client_id TEXT, account TEXT, name TEXT, sort_code TEXT, account_number TEXT,
        before_tax INTEGER, tax INTEGER, amount INTEGER, same_day INTEGER, approvals TEXT, state TEXT, asked_on TEXT)""",
    "CREATE TABLE IF NOT EXISTS movements (row INTEGER PRIMARY KEY, day TEXT, what TEXT, pot TEXT, client_id TEXT, payment TEXT, pence INTEGER)",
    "CREATE TABLE IF NOT EXISTS money_in (row INTEGER PRIMARY KEY, line TEXT UNIQUE, client_id TEXT, arrived TEXT, booked TEXT, sender TEXT, pence INTEGER, relief INTEGER DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS tasks (row INTEGER PRIMARY KEY, at TEXT, team TEXT, client_id TEXT, payment TEXT, line TEXT, text TEXT, message_to_client TEXT)",
    "CREATE TABLE IF NOT EXISTS not_paid (difference TEXT PRIMARY KEY, payment TEXT, amount INTEGER)",
    "CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)",
    "CREATE TABLE IF NOT EXISTS played (at TEXT, place INTEGER, PRIMARY KEY (at, place))",
)


def tax_year_begins(day):
    day = date.fromisoformat(f"{day}"[:10])
    return date(day.year - ((day.month, day.day) < (4, 6)), 4, 6)


class CoreAdminAway(Exception):
    pass


def sheet(file, name):
    book = openpyxl.load_workbook(file, read_only=True, data_only=True)
    heading, *rows = book[name].iter_rows(values_only=True)
    book.close()
    return [dict(zip(heading, row)) for row in rows if row[0]]


def day_text(value):
    return f"{value:%Y-%m-%d}" if isinstance(value, datetime) else value


class CoreAdmin:
    def __init__(self, file, days=None):
        self.database = Database(file)
        self.database.make(*TABLES)
        self.days = json.loads(DAYS.read_text(encoding="utf-8")) if days is None else days
        self._copy_once()

    def _copy_once(self):
        if self.database.rows("SELECT 1 FROM accounts LIMIT 1"):
            return
        accounts, banks = sheet(STARTING, "Accounts"), sheet(STARTING, "Bank accounts")
        clients = sheet(CLIENTS, "Clients") + sheet(MORE_CLIENTS, "Clients")
        people = sheet(CLIENTS, "People") + sheet(MORE_CLIENTS, "People")
        with self.database.change() as db:
            for row in clients:
                db.execute("INSERT INTO clients VALUES (?, ?, ?, ?)", [row["Client ID"], row["Client name"], row["Client type"], row["Product"]])
            for row in people:
                db.execute("INSERT INTO people VALUES (?, ?, ?)", [row["Client ID"], row["Role"], row["Full name"]])
            for row in accounts:
                db.execute("INSERT INTO accounts (number, client_id, product, status, took_money) VALUES (?, ?, ?, ?, ?)",
                           [row["Account number"], row["Client ID"], row["Product"], row["Status"], bool(row["Pension: first money taken on"])])
                for pot, column in (("cash", "Client's cash (pounds)"), ("going_out", "Money going out (pounds)")):
                    if row[column]:
                        self._move(db, OPENING_DAY, "Opening value", pot, from_sheet(row[column]), client_id=row["Client ID"])
            for row in banks:
                day = day_text(row["Confirmed on"])
                db.execute("INSERT INTO bank_accounts (client_id, name, sort_code, account_number, state, confirmed_on, usable_from) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           [row["Client ID"], row["Name on the bank account"], row["Sort code (made up)"], row["Account number (made up)"], row["Status"], day, day])

    # Settings of the stand-in, for the tests: is it away, is the money book right, is all money stopped

    def set(self, name, value):
        with self.database.change() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", [name, value])

    def _setting(self, name):
        rows = self.database.rows("SELECT value FROM settings WHERE name = ?", [name])
        return rows[0]["value"] if rows else ""

    def ask(self, order, values=()):
        if self._setting("away"):
            raise CoreAdminAway
        return self.database.rows(order, values)

    def _one(self, order, values=()):
        return next(iter(self.ask(order, values)), None)

    # What it gives

    def client(self, client_id):
        return self._one("SELECT * FROM clients WHERE client_id = ?", [client_id])

    def clients(self):
        return self.ask("SELECT * FROM clients ORDER BY client_id")

    def people(self, client_id):
        """Everyone who belongs to this client: the person, joint clients, directors, owners, trustees."""
        return self.ask("SELECT role, name FROM people WHERE client_id = ?", [client_id])

    def names_of(self, client_id):
        """Every name under which this client may send money: the client, for a person or joint clients each of them, and the confirmed bank account."""
        client = self.client(client_id)
        names = [client["name"]]
        if client["type"] in ("Individual", "Joint clients"):
            names += [row["name"] for row in self.ask("SELECT name FROM people WHERE client_id = ? AND role = 'Client'", [client_id])]
        return list(dict.fromkeys(names + [row["name"] for row in self.ask("SELECT name FROM bank_accounts WHERE client_id = ? AND state = 'Confirmed'", [client_id])]))

    def account(self, client_id):
        return self._one("SELECT * FROM accounts WHERE client_id = ? ORDER BY number LIMIT 1", [client_id])

    def bank_account(self, client_id):
        """The confirmed one, or None."""
        return self._one("SELECT * FROM bank_accounts WHERE client_id = ? AND state = 'Confirmed' ORDER BY row DESC LIMIT 1", [client_id])

    def holders(self, sort_code, account_number):
        return [row["client_id"] for row in self.ask("SELECT DISTINCT client_id FROM bank_accounts WHERE sort_code = ? AND account_number = ? AND state = 'Confirmed' ORDER BY client_id",
                                                     [sort_code, account_number])]

    def _shape(self, row):
        return row and row | {"approvals": json.loads(row["approvals"])}

    def ready_for_payments(self):
        """In the form of core admin: with its names, and in pounds. payments.from_core turns it round. Nothing here reads request, due or made_at."""
        return [self._as_core_admin(self._shape(row)) for row in self.ask("SELECT * FROM ready ORDER BY number")]

    def one(self, number):
        """One payment with the state of this moment, in the form of core admin."""
        payment = self.payment(number)
        return payment and self._as_core_admin(payment)

    def _as_core_admin(self, row):
        row = row | self._bank_days(row) | {"request": f"W-{row['number'][2:]}", "due": None, "made_at": row["approvals"][-1]["at"] if row["approvals"] else None}
        row["approvals"] = [{"who": given["by"], "role": given["role"], "at": given["at"]} for given in row["approvals"]]
        row |= {"full_number": row.pop("account_number"), "for_client": row.pop("amount"), "same_day": bool(row["same_day"])}
        return row | {part: Decimal(row[part]) / 100 for part in ("before_tax", "tax", "for_client")}

    def _bank_days(self, row):
        return self._one("SELECT confirmed_on, usable_from FROM bank_accounts WHERE client_id = ? AND sort_code = ? AND account_number = ? ORDER BY row DESC LIMIT 1",
                         [row["client_id"], row["sort_code"], row["account_number"]]) or {"confirmed_on": None, "usable_from": None}

    def payment(self, number):
        return self._shape(self._one("SELECT * FROM ready WHERE number = ?", [number]))

    def held_for(self, number):
        """What the pot "Money going out" holds for this payment."""
        return self._one("SELECT COALESCE(SUM(pence), 0) AS held FROM movements WHERE pot = 'going_out' AND payment = ?", [number])["held"]

    def pots(self, day):
        """Client's cash, money going out, tax and charges at the end of a day."""
        found = {row["pot"]: row["held"] for row in self.ask("SELECT pot, SUM(pence) AS held FROM movements WHERE day <= ? GROUP BY pot", [f"{day}"])}
        return {pot: found.get(pot, 0) for pot in ("cash", "going_out", "tax", "charges")}

    def fund_net(self, day):
        """Units sold less units bought on this day. The fund managers pay it, or take it when it is below zero."""
        return self._one("SELECT COALESCE(SUM(pence), 0) AS net FROM movements WHERE pot = 'units_sold' AND day = ?", [f"{day}"])["net"]

    def book_is_right(self):
        self.ask("SELECT 1")
        return not self._setting("book wrong")

    def sending_stopped(self):
        self.ask("SELECT 1")
        return bool(self._setting("all stopped"))

    def charges_run_on(self, day):
        """The monthly run of charges was released on this day."""
        return bool(self.ask("SELECT 1 FROM movements WHERE what = 'Monthly charges' AND day = ?", [f"{day}"]))

    def charges_in_the_pot(self, day):
        """What the pot is made of: [(what, pence)]."""
        return [(row["what"], row["pence"]) for row in self.ask("SELECT what, SUM(pence) AS pence FROM movements WHERE pot = 'charges' AND day <= ? GROUP BY what ORDER BY MIN(row)", [f"{day}"])]

    def money_in_answer(self, client_id, amount, arrived, line=None):
        """Core admin's own rules for money that came in on this day. It books nothing. When more than one thing is wrong, the first name counts, with the words of all.
        line is the number of the bank line: a line that is booked already does not count a second time."""
        account = self.account(client_id)
        if not account or account["status"] not in ("Open", "Waiting for the first money"):
            return Answer(NO_OPEN_ACCOUNT, f"{client_id} has no open account")
        product, single, against = account["product"], 0 if account["monthly"] else 1, []
        smallest = (SMALLEST_SINGLE if single else SMALLEST_MONTHLY)[product]
        if account["status"] == "Waiting for the first money" and product == "Investment Account":
            smallest = SMALLEST_FIRST_INVESTMENT
        with_relief = amount + amount // RELIEF_PART if product == "Personal Pension" else amount  # 800 pounds and 200 of relief are 1,000
        if with_relief < pence(smallest):
            against.append((TOO_SMALL, f"It is below the smallest payment of {smallest:,} pounds"))
        if product != "Investment Account":  # it has no yearly limit
            against += self._over_the_limit(client_id, product, account["took_money"], amount, arrived, line)
        return Answer(against[0][0], ". ".join(words for _, words in against)) if against else Answer(FINE, "")

    def _over_the_limit(self, client_id, product, took_money, amount, arrived, line):
        begins = tax_year_begins(arrived)
        limits = YEARLY.get(f"{begins}", {}) | ({"Personal Pension": PENSION_AFTER_TAKING_MONEY} if took_money else {})
        if product not in limits:
            return [(NO_LIMIT_YET, f"Core admin has no limit for the tax year from {in_words(begins)} yet")]
        paid = amount + self._one("SELECT COALESCE(SUM(pence), 0) AS paid FROM money_in WHERE client_id = ? AND arrived >= ? AND arrived < ? AND line IS NOT ?",
                                  [client_id, f"{begins}", f"{begins.replace(year=begins.year + 1)}", line])["paid"]
        pension = product == "Personal Pension"
        if paid + (paid // RELIEF_PART if pension else 0) <= pence(limits[product]):
            return []
        return [(PENSION_YEAR if pension else ISA_YEAR, f"The {'pension' if pension else 'ISA'} would go above {limits[product]:,} pounds in this tax year")]

    # What it takes

    def _move(self, db, day, what, pot, amount, client_id=None, payment=None):
        if amount:
            db.execute("INSERT INTO movements (day, what, pot, client_id, payment, pence) VALUES (?, ?, ?, ?, ?, ?)", [f"{day}", what, pot, client_id, payment, amount])

    def _state(self, db, number, state):
        db.execute("UPDATE ready SET state = ? WHERE number = ?", [state, number])

    def released(self, number, at):
        """Asked one last time, just before the list goes to the bank."""
        return self.one(number)["state"] == READY

    def not_taken(self):
        return []

    def sent(self, number, at):
        """The money left. A same-day charge is taken only when it was sent on the day of its approval."""
        payment = self.payment(number)
        if payment["state"] == SENT:
            return
        with self.database.change() as db:
            self._move(db, at.date(), "Sent", "going_out", -payment["amount"], payment["client_id"], number)
            if payment["same_day"] and payment["approvals"][-1]["at"][:10] == f"{at.date()}":
                self._move(db, at.date(), "Same-day charge", "charges", 2500, payment["client_id"], number)
                self._move(db, at.date(), "Same-day charge", "units_sold", 2500, payment["client_id"], number)
            self._state(db, number, SENT)

    def refused(self, number, at, text):
        """Never sent, so the money is still in the pot. The next try has a new number and carries the tax."""
        payment = self.payment(number)
        if payment["state"] == REFUSED:
            return
        with self.database.change() as db:
            self._state(db, number, REFUSED)
            self._task(db, at, "Customer Services", payment["client_id"], number, f"The bank refused payment {number}. Ask the client for a new bank account.", "")

    def came_back(self, number, at, kind):
        payment = self.payment(number)
        if payment["state"] == CAME_BACK:
            return
        with self.database.change() as db:
            self._move(db, at.date(), "Came back", "going_out", payment["amount"], payment["client_id"], number)
            db.execute("UPDATE bank_accounts SET state = 'Not used any more' WHERE client_id = ? AND account_number = ?", [payment["client_id"], payment["account_number"]])
            self._state(db, number, CAME_BACK)
        self.return_reason(number, payment["client_id"], at, kind)

    def return_reason(self, number, client_id, at, kind):
        """The next step goes by the kind. While nobody knows the reason, Payments asks the bank. After a death nobody writes to the client."""
        team, words, message = "Customer Services", f"Payment {number} came back: {kind}. Ask the client for a new bank account.", "Your payment came back. We will call you."
        if kind == "Client may have died":
            team, words, message = "Client Care", "The client may have died. Do not write to the client or the family before you have looked.", ""
        elif kind == "Client sent it back":
            words = f"The client sent payment {number} back. Call the client."
        elif kind == "Not said":
            team, words, message = "Payments", f"Payment {number} came back without a clear reason. Ask the bank.", ""
        with self.database.change() as db:
            self._task(db, at, team, client_id, number, words, message)

    def not_paid(self, number, amount, difference, at):
        """This part of a payment never reached the client, so it waits in "Money going out" for a payment of the missing part. The payment stays "Sent".
        The number of the difference makes sure that it counts once."""
        payment = self.payment(number)
        with self.database.change() as db:
            if not db.execute("INSERT OR IGNORE INTO not_paid VALUES (?, ?, ?)", [difference, number, amount]).rowcount:
                return
            self._move(db, at.date(), "Not paid", "going_out", amount, payment["client_id"], f"{number} missing")
            self._task(db, at, "Customer Services", payment["client_id"], number, f"The client did not get {amount / 100:,.2f} pounds of payment {number}. Prepare the missing part.", "")

    def money_in(self, line, client_id, amount, arrived, sender, at):
        """Buys units at the price of the day of booking. It checks its rules again. One bank line is booked once: the same message gets the same answer, and
        another client or amount is refused."""
        before = self._one("SELECT client_id, pence FROM money_in WHERE line = ?", [line])
        if before:
            return Answer(FINE, "") if (before["client_id"], before["pence"]) == (client_id, amount) else Answer(OTHER_BOOKING, f"It has this bank line already, for {before['client_id']}")
        answer = self.money_in_answer(client_id, amount, arrived)
        if answer.name != FINE:
            return answer
        with self.database.change() as db:
            if db.execute("INSERT OR IGNORE INTO money_in (line, client_id, arrived, booked, sender, pence) VALUES (?, ?, ?, ?, ?, ?)",
                          [line, client_id, arrived, f"{at.date()}", sender, amount]).rowcount:
                self._move(db, at.date(), "Money in", "units_sold", -amount, client_id, line)
                db.execute("UPDATE accounts SET status = 'Open' WHERE client_id = ? AND status = 'Waiting for the first money'", [client_id])
        return answer

    def moved(self, pot, amount, at, what, payment):
        """Our charges left for Fernhaven's account, or tax went to HMRC."""
        with self.database.change() as db:
            if not db.execute("SELECT 1 FROM movements WHERE payment = ? AND pot = ?", [payment, pot]).fetchone():
                self._move(db, at.date(), what, pot, -amount, None, payment)

    def relief_arrived(self, line, parts, at):
        """Tax relief from HMRC, shared among the accounts: [(client, pence)]."""
        with self.database.change() as db:
            if db.execute("SELECT 1 FROM movements WHERE payment = ?", [line]).fetchone():
                return
            for client_id, amount in parts:
                self._move(db, at.date(), "Tax relief", "units_sold", -amount, client_id, line)

    def _task(self, db, at, team, client_id, payment, text, message, line=None):
        db.execute("INSERT INTO tasks (at, team, client_id, payment, line, text, message_to_client) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   [f"{at:%Y-%m-%d %H:%M}", team, client_id, payment, line, text, message])

    def task(self, at, team, client_id, text, line=None):
        """Also stands in for the CRM's list of tasks."""
        with self.database.change() as db:
            if not (line and db.execute("SELECT 1 FROM tasks WHERE line = ?", [line]).fetchone()):
                self._task(db, at, team, client_id, None, text, "", line)

    def tasks(self):
        return self.ask("SELECT * FROM tasks ORDER BY row")

    # What core admin's own people do. The practice days and the tests call these

    def approve(self, client_id, before_tax, approvals, tax=0, same_day=False, kind=WITHDRAWAL, replaces=None, asked_on=None):
        """The last approval: the units are sold, and one payment is on the list. Approvals are [(sign-in name, role, time)].
        asked_on is the day on which the client asked. A next try keeps the day of the first request."""
        bank, account = self.bank_account(client_id), self.account(client_id)
        approvals = [{"by": by, "role": role, "at": f"{at}"} for by, role, at in approvals]
        day, amount = approvals[-1]["at"][:10], before_tax - tax
        old = self.payment(replaces) if replaces else None
        asked_on = asked_on or (old["asked_on"] if old else approvals[0]["at"][:10])
        with self.database.change() as db:
            number = f"P-{db.execute('SELECT COUNT(*) FROM ready').fetchone()[0] + 1:04}"
            again = old and old["state"] in (CAME_BACK, REFUSED)
            if again:  # the money is in the pot already. The tax stands on the first number that was sent
                amount = old["amount"]
                self._move(db, day, "New number", "going_out", -amount, client_id, old["number"])
                tax = 0 if old["state"] == CAME_BACK else old["tax"]
            elif kind == MISSING_PART:
                self._move(db, day, "Missing part", "going_out", -amount, client_id)
            else:
                self._move(db, day, kind, "units_sold", before_tax, client_id, number)
                self._move(db, day, "Tax", "tax", tax, client_id, number)
            self._move(db, day, kind, "going_out", amount, client_id, number)
            db.execute("INSERT INTO ready VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       [number, replaces, kind, client_id, account["number"], bank["name"], bank["sort_code"], bank["account_number"], before_tax, tax, amount, same_day, json.dumps(approvals), READY, asked_on])
        return number

    def cancel(self, number, at):
        """Before it was sent. The money goes back into the account."""
        payment = self.payment(number)
        with self.database.change() as db:
            self._move(db, at.date(), "Cancelled", "going_out", -payment["amount"], payment["client_id"], number)
            self._move(db, at.date(), "Cancelled", "tax", -payment["tax"], payment["client_id"], number)
            self._move(db, at.date(), "Cancelled", "units_sold", -payment["before_tax"], payment["client_id"], number)
            self._state(db, number, CANCELLED)

    def stop_client(self, client_id, stopped=True):
        with self.database.change() as db:
            db.execute("UPDATE ready SET state = ? WHERE client_id = ? AND state = ?", [ON_HOLD if stopped else READY, client_id, READY if stopped else ON_HOLD])

    def new_bank_account(self, client_id, name, sort_code, account_number, confirmed_on):
        """After the call back it waits 3 working days."""
        usable = add_working_days(date.fromisoformat(confirmed_on), NEW_ACCOUNT_WAITS)
        with self.database.change() as db:
            db.execute("UPDATE bank_accounts SET state = 'Not used any more' WHERE client_id = ?", [client_id])
            db.execute("INSERT INTO bank_accounts (client_id, name, sort_code, account_number, state, confirmed_on, usable_from) VALUES (?, ?, ?, ?, 'Confirmed', ?, ?)",
                       [client_id, name, sort_code, account_number, confirmed_on, f"{usable}"])

    def release_charges(self, amount, at):
        with self.database.change() as db:
            self._move(db, at.date(), "Monthly charges", "charges", amount)
            self._move(db, at.date(), "Monthly charges", "units_sold", amount)

    def change_line(self, number, **parts):
        """For the tests: something in core admin's list or book is not what it should be."""
        with self.database.change() as db:
            db.execute(f"UPDATE ready SET {', '.join(f'{name} = ?' for name in parts)} WHERE number = ?", [*parts.values(), number])

    def change_account(self, client_id, **parts):
        """For the tests, such as a client who pays every month."""
        with self.database.change() as db:
            db.execute(f"UPDATE accounts SET {', '.join(f'{name} = ?' for name in parts)} WHERE client_id = ?", [*parts.values(), client_id])

    def play(self, now):
        """The practice days: what the other teams did, up to this moment. Each step happens once."""
        for place, step in enumerate(self.days):
            at = datetime.strptime(step["at"], "%Y-%m-%d %H:%M")
            if at > now:
                continue
            with self.database.change() as db:
                new = db.execute("INSERT OR IGNORE INTO played VALUES (?, ?)", [step["at"], place]).rowcount
            if new and step["what"] == "Approved":
                self.approve(step["client"], pence(step["before tax"]), [tuple(approval) for approval in step["approvals"]], pence(step.get("tax", "0")),
                             step.get("same-day", False), step.get("kind", WITHDRAWAL))
            elif new and step["what"] == "Charges":
                self.release_charges(pence(step["pounds"]), at)
