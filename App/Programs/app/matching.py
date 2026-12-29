"""Every bank line gets its place at 08:00, by fixed rules in a fixed order. Then the tool looks the other way: each payment that we sent must be there."""
import re
from datetime import date, datetime, timedelta

from app import bankfile
from app import differences as d
from app import payments as p
from app.bankfile import Refused, signed
from app.core import PROJECTS, sheet
from app.dates import LISTED, at, days_between
from app.exact import from_sheet, money, pounds
from app.exchange import patiently
from app.record import CODE
from app.texts import say

OPENING = {p.CLIENTS_MONEY: 410000, p.FERNHAVEN: 5000000}  # 31 December 2026
TODAY = "BL-T-"  # the practice bank's number for money that came during the day
FILES = {p.CLIENTS_MONEY: "clients", p.FERNHAVEN: "fernhaven"}
OLD_LINES = PROJECTS / "Programs" / "data" / "bank-lines-2026.csv"
OLD_RECORDS = PROJECTS / "Shared" / "Clients" / "client-history.xlsx"
NUMBER, FUND_DAY = re.compile(r"\b([PF]-\d{4,})\b"), re.compile(r"^FUND NET(?: (\d\d)(\d\d))?$")
FITS, OWN_FITS, FUNDS_FIT, BOOKED, BACK, CLOSES, OPENS = "Payment fits", "Own payment fits", "Fund managers fit", "Booked", "Came back", "Closes a difference", "Difference"
WERE_SENT = (p.SENT, p.NO_ANSWER, p.CAME_BACK)


class Matching:
    def __init__(self, tool):
        self.tool, self.database, self.record, self.differences = tool, tool.database, tool.record, tool.differences
        self.database.make(
            "CREATE TABLE IF NOT EXISTS bank_files (day TEXT, account TEXT, opening INTEGER, closing INTEGER, count INTEGER, loaded_at TEXT, PRIMARY KEY (day, account))",
            "CREATE TABLE IF NOT EXISTS bank_files_refused (print TEXT PRIMARY KEY, day TEXT, account TEXT, why TEXT, at TEXT)",
            "CREATE TABLE IF NOT EXISTS mornings (day TEXT PRIMARY KEY, matched_at TEXT)",
            # settled: from this day on, the money of an "In" line is not waiting any more
            """CREATE TABLE IF NOT EXISTS bank_lines (line TEXT PRIMARY KEY, account TEXT, day TEXT, way TEXT, pence INTEGER, name TEXT, sort_code TEXT, account_number TEXT, reference TEXT, text TEXT,
                step TEXT, result TEXT, payment TEXT, client_id TEXT, difference TEXT, handled_at TEXT, settled TEXT)""")
        if not self.database.rows("SELECT 1 FROM bank_lines LIMIT 1"):
            self._old_year()

    # The files

    def waited_for(self, account):
        rows = self.database.rows("SELECT MAX(day) AS day FROM bank_files WHERE account = ?", [account])
        return self._day_after(date.fromisoformat(rows[0]["day"])) if rows[0]["day"] else self.tool.first_day

    def _day_after(self, day):
        """The next day of the bank. After the end of the list of bank holidays its own file proves that it worked, also when nobody or the wrong answer said so."""
        found = self.tool.days.next_possible_day(day)
        proved = [one for one in days_between(day + timedelta(1), found - timedelta(1)) if LISTED.may_be_working_day(one) and self._file_is_there(one)]
        return proved[0] if proved else found

    def _file_is_there(self, day):
        return bool(self.database.rows("SELECT 1 FROM bank_files WHERE day = ?", [f"{day}"])) or any(self.tool.exchange.day_file(name, day) for name in FILES.values())

    def last_matched(self):
        rows = self.database.rows("SELECT MAX(day) AS day FROM mornings")
        return date.fromisoformat(rows[0]["day"]) if rows[0]["day"] else None

    def missing_files(self, day):
        """The days before this one that are not matched. On the first day the opening balance counts as the last file."""
        last = self.last_matched()
        first = self._day_after(last) if last else self.tool.first_day
        return self.tool.days.working_days(first, day - timedelta(1))

    def last_balance(self, account):
        """The closing balance of the last file that was matched."""
        rows = self.database.rows("SELECT closing FROM bank_files JOIN mornings USING (day) WHERE account = ? ORDER BY day DESC LIMIT 1", [account])
        return rows[0]["closing"] if rows else OPENING[account]

    def closing(self, account, day):
        return self.database.rows("SELECT closing FROM bank_files WHERE account = ? AND day = ?", [account, f"{day}"])[0]["closing"]

    def holds_enough(self, account, rows, day):
        """Release check 2: the last balance and the money of the fund managers since then, less what was already sent since that balance."""
        last = self.last_matched()
        since = self._day_after(last) if last else self.tool.first_day
        there = self.last_balance(account) + (sum(self.tool.core.fund_net(one) for one in self.tool.days.working_days(since, day)) if account == p.CLIENTS_MONEY else 0)
        there += sum(line["pence"] for line in self.lines("account = ? AND day >= ? AND line LIKE ?", [account, f"{since}", f"{TODAY}%"]))  # it can be invested today, and then the fund managers' amount is less
        going = [row["number"] for row in rows]
        gone = sum(row["amount"] for row in self.tool.payments.all("from_account = ? AND state IN (?, ?) AND sent_on >= ?", [account, p.SENT, p.NO_ANSWER, f"{since}"]) if row["number"] not in going)
        return there - gone >= sum(row["amount"] for row in rows if row["from_account"] == account)

    def load(self, account, file, now):
        """Uses the whole file or nothing of it. Gives the reason when it was refused."""
        day, mark = self.waited_for(account), patiently(lambda: bankfile.fingerprint(file))
        last = self.database.rows("SELECT closing FROM bank_files WHERE account = ? ORDER BY day DESC LIMIT 1", [account])
        opening = last[0]["closing"] if last else OPENING[account]
        try:
            closing, lines = bankfile.check(patiently(lambda: bankfile.read(file)), FILES[account].upper(), day, opening, lambda line: bool(self.database.rows("SELECT 1 FROM bank_lines WHERE line = ?", [line])) and not line.startswith(TODAY))
        except Refused as problem:
            with self.database.change() as db:
                if db.execute("INSERT OR IGNORE INTO bank_files_refused VALUES (?, ?, ?, ?, ?)", [mark, f"{day}", account, f"{problem}", f"{now:%Y-%m-%d %H:%M}"]).rowcount:
                    self.record.add(db, now, CODE, "Bank file refused", f"{account}, {day}", why=f"{problem}")
            return f"{problem}"
        with self.database.change() as db:
            db.execute("INSERT INTO bank_files VALUES (?, ?, ?, ?, ?, ?)", [f"{day}", account, opening, closing, len(lines), f"{now:%Y-%m-%d %H:%M}"])
            for line in lines:
                if not self.line(line["line"]):  # money that came during the day is there already
                    self._add_line(db, account, line)
            self.record.add(db, now, CODE, "Bank file loaded", f"{account}, {day}", lines=len(lines), closing=money(closing))
        return ""

    def _add_line(self, db, account, line, **more):
        row = line | {"account": account} | more
        db.execute(f"INSERT INTO bank_lines ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))

    def refused(self):
        """A file that was refused, while its day is still waited for."""
        return [row for row in self.database.rows("SELECT * FROM bank_files_refused ORDER BY at") if row["day"] == f"{self.waited_for(row['account'])}"]

    # One morning

    def work(self, now):
        """Takes each file that is there, and matches each day for which both files are there. After a break it goes on where it was."""
        while True:
            for account, name in FILES.items():
                file = self.tool.exchange.day_file(name, self.waited_for(account))
                if file and not self.database.rows("SELECT 1 FROM bank_files_refused WHERE print = ?", [bankfile.fingerprint(file)]):
                    self.load(account, file, now)
            last = self.last_matched()
            day = self._day_after(last) if last else self.tool.first_day
            both = len(self.database.rows("SELECT 1 FROM bank_files WHERE day = ?", [f"{day}"])) == len(FILES)
            if not both or now < at(LISTED.next_possible_day(day), "matching_time"):
                return
            self.match(day, now)

    def money_of_today(self, now):
        """The practice function: a client's money is matched and booked by the usual rules, without waiting for the file of the day."""
        for line in [bankfile.line_of(row) for rows in self.tool.exchange.paid_in() for row in rows]:
            if line["line"].startswith(TODAY) and line["day"] == f"{now.date()}" and line["way"] == "In" and line["pence"] > 0 and not self.line(line["line"]):
                with self.database.change() as db:
                    self._add_line(db, p.CLIENTS_MONEY, line)
        for line in self.lines("line LIKE ? AND handled_at IS NULL", [f"{TODAY}%"]):
            self._place(line, now)

    def match(self, day, now):
        lines = self.database.rows("SELECT * FROM bank_lines WHERE day = ? AND handled_at IS NULL", [f"{day}"])
        for line in sorted(lines, key=self._order):
            self._place(line, now)
        self._no_fund_line(day, now)
        self._not_there(day, now)
        self.tool.duties.prepare(now, day)
        self.tool.balance.work_out(day, now)
        with self.database.change() as db:
            db.execute("INSERT OR IGNORE INTO mornings VALUES (?, ?)", [f"{day}", f"{now:%Y-%m-%d %H:%M}"])
            self.record.add(db, now, CODE, "Bank file matched", f"{day}")
        self.tool.balance.top_up(now)

    def _order(self, line):
        """The steps: our payment numbers first, then money that comes back, the fund managers, and everything else."""
        step = (0 if line["way"] == "Out" else 1) if NUMBER.search(line["reference"]) else 2 if self._is(line, "fund managers") else 3
        return step, line["account"], line["line"]

    def _is(self, line, payee):
        fixed = self.tool.payees.get(payee)
        return (line["sort_code"], line["account_number"]) == (fixed["sort_code"], fixed["account_number"])

    def _same_side(self, line, payment):
        return (line["sort_code"], line["account_number"]) == (payment["sort_code"], payment["account_number"])

    def lines(self, where="1", values=()):
        return self.database.rows(f"SELECT * FROM bank_lines WHERE {where} ORDER BY line", values)

    def line(self, number):
        return next(iter(self.lines("line = ?", [number])), None)

    def _result(self, db, line, now, step, result, settled=None, **more):
        """settled is the day of the line itself, unless the money still waits (None) or was booked today."""
        parts = {"step": step, "result": result, "handled_at": f"{now:%Y-%m-%d %H:%M}", "settled": settled and f"{settled}"} | more
        db.execute(f"UPDATE bank_lines SET {', '.join(f'{name} = ?' for name in parts)} WHERE line = ?", [*parts.values(), line["line"]])
        self.record.add(db, now, CODE, "Bank line placed", line["line"], more.get("client_id"), result=result, payment=more.get("payment"), difference=more.get("difference"))

    def _place(self, line, now):
        found = NUMBER.search(line["reference"])
        payment = self.tool.payments.get(found[1]) if found else None
        if line["way"] == "Out" and self._is(line, "fund managers") or line["way"] == "In" and self._is(line, "fund managers"):
            return self._funds(line, now)
        if line["way"] == "Out" and payment and self._goes_back(line, payment):
            with self.database.change() as db:
                return self._result(db, line, now, BACK, f"{payment['number']} went back: {line['text'].lower() or 'no reason'}", line["day"], payment=payment["number"])
        if line["way"] == "Out":
            return self._out(line, payment, now) if payment and line["account"] == payment["from_account"] else self._bank_or_unknown(line, now)
        if payment and payment["state"] in WERE_SENT and self._in_with_number(line, payment, now):
            return None
        if self._puts_right(line, now) or self._bank_line(line, now) or self.tool.duties.relief(line, now):
            return None
        return self.tool.money_in.place(line, now)

    # Money out

    def _out(self, line, payment, now):
        number, day = payment["number"], line["day"]
        if payment["state"] not in WERE_SENT:
            return self._not_ours(line, now, payment)
        if self.lines("payment = ? AND account = ? AND way = 'Out' AND line != ?", [number, line["account"], line["line"]]):
            return self._second_line(line, payment, now)
        if payment["state"] == p.NO_ANSWER:  # the bank never answered, and now we know that the money left
            self.tool.lists.was_sent(payment, datetime.fromisoformat(self.tool.lists.get(payment["list"])["released_at"]), now, "The bank's file")
        short = payment["amount"] - line["pence"]
        with self.database.change() as db:
            late = self._close_first(db, number, line["account"], now)
            if not self._same_side(line, payment):
                whose = payment["client_id"] or payment["name"]
                difference = self.differences.open(db, now, d.OTHER_ACCOUNT, line["account"], day, short, line["line"], number, say("stop_other_account", now, amount=pounds(line["pence"]), whose=whose),
                                                   sent=payment["amount"], paid=line["pence"])
                return self._result(db, line, now, OPENS, "Another bank account. Urgent", day, payment=number, client_id=payment["client_id"], difference=difference)
            if short:
                difference = self.differences.open(db, now, d.OTHER_AMOUNT, line["account"], day, short, line["line"], number, sent=payment["amount"], paid=line["pence"])
                words = f"Another amount, {money(abs(short))} too {'little' if short > 0 else 'much'}"
                return self._result(db, line, now, OPENS, words, day, payment=number, client_id=payment["client_id"], difference=difference)
            what = FITS if number[0] == "P" else f"{OWN_FITS}: {payment['kind']}"
            return self._result(db, line, now, FITS if number[0] == "P" else OWN_FITS, what + (", late. Closes kind 1" if late else ""), day, payment=number, client_id=payment["client_id"], difference=late)

    def _goes_back(self, line, payment):
        """A payment between our two accounts that comes back leaves the account in which it arrived, once for each time that the other account has it again."""
        if payment["state"] not in WERE_SENT or line["pence"] != payment["amount"] or (line["account"], "In") not in self.places(payment):
            return False
        back = [row for row in self.lines("account = ? AND way = 'In' AND pence = ? AND reference LIKE '%F-%'", [payment["from_account"], line["pence"]]) if NUMBER.search(row["reference"]) and NUMBER.search(row["reference"])[1] == payment["number"]]
        return len(back) > len(self.lines("payment = ? AND account = ? AND way = 'Out'", [payment["number"], line["account"]]))

    def never_arrived(self, db, payment, now):
        """It came back, so nobody waits any more until it arrives in our other account."""
        for row in [self.differences._shape(dict(row)) for row in db.execute("SELECT * FROM differences WHERE closed IS NULL AND kind = 1 AND payment = ? AND account != ?", [payment["number"], payment["from_account"]])]:
            self.differences.close(db, row, now, "The payment came back")

    def there(self, payment, account, day):
        """What a payment brought into one of our own accounts, and what of it is still there."""
        return sum(signed(line) for line in self.lines("payment = ? AND account = ? AND day <= ?", [payment["number"], account, f"{day}"]))

    def _close_first(self, db, number, account, now):
        """The line that we waited for is there. Gives the number of the difference."""
        rows = [self.differences._shape(dict(row)) for row in db.execute("SELECT * FROM differences WHERE closed IS NULL AND kind = 1 AND payment = ? AND account = ?", [number, account])]
        for row in rows:
            self.differences.close(db, row, now, "The bank line arrived")
        return rows[0]["number"] if rows else None

    def _second_line(self, line, payment, now):
        """The same number once more: the bank sends the rest, or it paid twice."""
        rest = next((row for row in self.differences.open_ones(kind=d.OTHER_AMOUNT, payment=payment["number"]) if row["effect"] == line["pence"]), None)
        with self.database.change() as db:
            if rest and self._same_side(line, payment):
                self.differences.close(db, rest, now, "The bank sent the rest")
                return self._result(db, line, now, CLOSES, "Closes kind 3: the bank sent the rest", line["day"], payment=payment["number"], client_id=payment["client_id"], difference=rest["number"])
            difference = self.differences.open(db, now, d.TWICE, line["account"], line["day"], -line["pence"], line["line"], payment["number"], sent=payment["amount"], paid=line["pence"])
            return self._result(db, line, now, OPENS, f"Paid twice, {money(line['pence'])}", line["day"], payment=payment["number"], client_id=payment["client_id"], difference=difference)

    def _bank_or_unknown(self, line, now):
        return self._bank_line(line, now) or self._not_ours(line, now)

    def _not_ours(self, line, now, payment=None):
        with self.database.change() as db:
            difference = self.differences.open(db, now, d.NOT_OURS, line["account"], line["day"], -line["pence"], line["line"], payment and payment["number"], say("stop_not_ours", now, amount=pounds(line["pence"])), paid=line["pence"])
            self._result(db, line, now, OPENS, "We did not send this. Urgent", line["day"], difference=difference)

    def _bank_line(self, line, now):
        """The bank itself: a charge, interest, or a charge given back."""
        ours = self.tool.payees.get("clients")
        if line["name"].strip().casefold() != "bank" or line["sort_code"] != ours["sort_code"]:
            return False
        amount = signed(line)
        before = next((row for row in self.differences.open_ones(kind=d.BANK_CHARGE, account=line["account"]) if row["effect"] == -amount), None)
        with self.database.change() as db:
            if before:
                self.differences.close(db, before, now, "The bank put it right")
                self._result(db, line, now, CLOSES, "Closes kind 10: the bank put it right", line["day"], difference=before["number"])
            else:
                difference = self.differences.open(db, now, d.BANK_CHARGE, line["account"], line["day"], amount, line["line"], paid=line["pence"])
                self._result(db, line, now, OPENS, f"The bank's own {'charge' if amount < 0 else 'interest'}, {money(line['pence'])}", line["day"], difference=difference)
        return True

    # Money in with the number of a payment

    def _in_with_number(self, line, payment, now):
        """False when the number is only written there, but the money does not belong to this payment."""
        number, day = payment["number"], line["day"]
        if payment["from_account"] != line["account"]:
            return self._own_other_side(line, payment, now)
        wrong = {row["kind"]: row for row in self.differences.open_ones(payment=number, account=line["account"])}
        twice, much, away = wrong.get(d.TWICE), wrong.get(d.OTHER_AMOUNT), wrong.get(d.OTHER_ACCOUNT)
        place = dict(payment=number, client_id=payment["client_id"])
        if away and line["account_number"] == self.line(away["line"])["account_number"] and line["pence"] == away["facts"]["paid"]:
            with self.database.change() as db:
                if away["facts"].get("client_paid"):
                    self.differences.close(db, away, now, "The money is back, and the client was paid")
                else:
                    self.differences.change(db, away, now, away["effect"] + line["pence"], how="The money is back. The client is not paid yet", back=True)
                self._result(db, line, now, CLOSES, "The money of kind 4 is back", day, difference=away["number"], **place)
            return True
        if not self._same_side(line, payment):
            return False
        for row, right, words in ((twice, twice and line["pence"] == -twice["effect"], "Closes kind 5: the bank gave the second payment back"), (much, much and line["pence"] == -much["effect"], "Closes kind 3: the bank got it back")):
            if row and right:
                with self.database.change() as db:
                    self.differences.close(db, row, now, "The bank put it right")
                    self._result(db, line, now, CLOSES, words, day, difference=row["number"], **place)
                return True
        if payment["state"] == p.SENT and line["pence"] == payment["amount"]:
            self.tool.returns.came_back(line, payment, now)
            return True
        return False

    def _own_other_side(self, line, payment, now):
        """The other end of a payment between our two accounts."""
        source = self.tool.payees.get("clients" if payment["from_account"] == p.CLIENTS_MONEY else "fernhaven")
        target = self.tool.payees.get("fernhaven" if payment["from_account"] == p.CLIENTS_MONEY else "clients")
        if payment["account_number"] != target["account_number"] or line["account_number"] != source["account_number"]:
            return False
        short = payment["amount"] - line["pence"]
        with self.database.change() as db:
            late = self._close_first(db, payment["number"], line["account"], now)
            difference = self.differences.open(db, now, d.OTHER_AMOUNT, line["account"], line["day"], -short, line["line"], payment["number"], sent=payment["amount"], paid=line["pence"]) if short else late
            self._result(db, line, now, OPENS if short else OWN_FITS, f"Another amount, {money(abs(short))}" if short else f"{OWN_FITS}: {payment['kind']}" + (", late. Closes kind 1" if late else ""),
                         line["day"], payment=payment["number"], difference=difference)
        return True

    def _puts_right(self, line, now):
        """Money that left without us comes back from the same account."""
        for row in self.differences.open_ones(kind=d.NOT_OURS, account=line["account"]):
            out = self.line(row["line"])
            if self._same_side(line, out) and line["pence"] == out["pence"]:
                with self.database.change() as db:
                    self.differences.close(db, row, now, "The money is back")
                    self._result(db, line, now, CLOSES, "Closes kind 2: the money is back", line["day"], difference=row["number"])
                return True
        return False

    # The fund managers

    def _funds(self, line, now):
        words, day = FUND_DAY.match(line["reference"].strip()), date.fromisoformat(line["day"])
        got, earlier = signed(line), bool(words and words[1])
        if earlier:  # FUND NET 0601: they put right what was wrong on 6 January
            before = next((row for row in self.differences.open_ones(kind=d.FUNDS) if f"{date.fromisoformat(row['day']):%d%m}" == words[1] + words[2]), None)
            if before:
                left = before["effect"] + got
                with self.database.change() as db:
                    self.differences.change(db, before, now, left, how="The fund managers put it right" if not left else "A part was put right", close=not left)
                    self._result(db, line, now, CLOSES, "Closes kind 9" if not left else f"A part of kind 9. {money(abs(left))} are still open", day, difference=before["number"])
                return
        first = not earlier and not self.lines("step IN (?, ?) AND day = ? AND line != ? AND reference = 'FUND NET'", [FUNDS_FIT, OPENS, line["day"], line["line"]])
        expected = self.tool.core.fund_net(day) if first else 0
        with self.database.change() as db:
            if got == expected:
                return self._result(db, line, now, FUNDS_FIT, FUNDS_FIT, day)
            difference = self.differences.open(db, now, d.FUNDS, line["account"], day, got - expected, line["line"], expected=expected, paid=got)
            return self._result(db, line, now, OPENS, f"Fund managers: {money(abs(got - expected))} too {'little' if got < expected else 'much'}", day, difference=difference)

    def _no_fund_line(self, day, now):
        expected = self.tool.core.fund_net(day)
        there = self.lines("day = ? AND reference = 'FUND NET' AND account = ?", [f"{day}", p.CLIENTS_MONEY])
        if expected and not there and not self.differences.all("kind = ? AND day = ? AND line IS NULL", [d.FUNDS, f"{day}"]):
            with self.database.change() as db:
                self.differences.open(db, now, d.FUNDS, p.CLIENTS_MONEY, day, -expected, expected=expected, paid=0)

    # The other way

    def _not_there(self, day, now):
        """Each payment that we sent until this day must be in the file of the account it left, and of our other account if it went there."""
        for payment in self.tool.payments.all("sent_on <= ? AND state IN (?, ?, ?)", [f"{day}", *WERE_SENT]):
            for account, way in self.places(payment):
                if way == "In" and (payment["not_paid"] >= payment["amount"] or payment["state"] == p.CAME_BACK):  # it went elsewhere, and is paid again with a new number
                    continue
                if self.lines("payment = ? AND account = ? AND way = ?", [payment["number"], account, way]) or self.differences.open_ones(kind=d.NOT_THERE_YET, payment=payment["number"], account=account):
                    continue
                silent = payment["state"] == p.NO_ANSWER  # core admin does not know it as sent, so there is no gap
                with self.database.change() as db:
                    self.differences.open(db, now, d.NOT_THERE_YET, account, day, 0 if silent else payment["amount"] * (1 if way == "Out" else -1), payment=payment["number"], sent=payment["amount"], no_answer=silent)

    def places(self, payment):
        other = {self.tool.payees.get("clients")["account_number"]: p.CLIENTS_MONEY, self.tool.payees.get("fernhaven")["account_number"]: p.FERNHAVEN}.get(payment["account_number"])
        return [(payment["from_account"], "Out")] + ([(other, "In")] if other and payment["source"] == "Own" else [])

    # The old year, once

    def _old_year(self):
        """The 23 bank lines of 2026, compared with our old records of withdrawals and transfers."""
        old = {row["Withdrawal ID"]: (from_sheet(row["Amount asked for (pounds)"]), row["Client ID"]) for row in sheet(OLD_RECORDS, "Withdrawals")}
        old |= {row["Transfer ID"]: (from_sheet(row["Amount (pounds)"]), row["Client ID"]) for row in sheet(OLD_RECORDS, "Transfers")}
        first = datetime.combine(self.tool.first_day, datetime.min.time()).replace(hour=8)
        with self.database.change() as db:
            for line in map(bankfile.line_of, bankfile.read(OLD_LINES)):
                found = old.get(line["reference"].split()[-1])
                if not found:
                    difference = self.differences.open(db, first, d.UNKNOWN, p.CLIENTS_MONEY, line["day"], 0, line["line"])
                    self._add_line(db, p.CLIENTS_MONEY, line, step=OPENS, result="Money in, and we do not know from whom", difference=difference, handled_at=f"{first:%Y-%m-%d %H:%M}")
                    continue
                short = found[0] - line["pence"]
                words = f"{line['reference'].split()[-1]} asked for {money(found[0])}, so {money(short)} are missing. Core admin found this too" if short else "Fits our old records"
                self._add_line(db, p.CLIENTS_MONEY, line, step=OPENS if short else FITS, result=words, client_id=found[1], handled_at=f"{first:%Y-%m-%d %H:%M}", settled=line["day"])

    def old_findings(self):
        return self.lines("day < '2027-01-01' AND step = ?", [OPENS])

    def paid_in_2026(self, sort_code, account_number):
        return bool(self.lines("day < '2027-01-01' AND way = 'Out' AND sort_code = ? AND account_number = ?", [sort_code, account_number]))
