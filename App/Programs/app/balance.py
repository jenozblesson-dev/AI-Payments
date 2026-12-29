"""Does the bank hold what it should? Worked out for the end of each working day, to the penny. And Fernhaven's top-up, when the bank holds too little."""
import json

from app import differences as d
from app import own
from app import payments as p
from app.bankfile import signed
from app.exact import money, pounds
from app.matching import OPENING
from app.record import CODE
from app.sums import top_up_needed
from app.texts import say

POTS = {"cash": "Client's cash", "going_out": "Money going out", "tax": "Tax for HMRC", "charges": "Fernhaven's charges"}
WAITING, TOP_UP, START, OWN_IN, OWN_OUT = "Money that still waits here", "Our own top-up", "On 31 December 2026", "Came in", "Went out"
AGAIN = "Did not arrive, and is paid again"
UNSENT = (p.NEEDS_APPROVAL, p.READY, p.IN_LIST)


class Balance:
    def __init__(self, tool):
        self.tool, self.database, self.record = tool, tool.database, tool.record
        self.database.make("CREATE TABLE IF NOT EXISTS balances (day TEXT, account TEXT, parts TEXT, should INTEGER, there INTEGER, gap INTEGER, explained TEXT, checked_at TEXT, PRIMARY KEY (day, account))")

    def of(self, day, account=p.CLIENTS_MONEY):
        rows = self.database.rows("SELECT * FROM balances WHERE day = ? AND account = ?", [f"{day}", account])
        return rows[0] | {"parts": json.loads(rows[0]["parts"]), "explained": json.loads(rows[0]["explained"])} if rows else None

    def last(self, account=p.CLIENTS_MONEY):
        rows = self.database.rows("SELECT MAX(day) AS day FROM balances WHERE account = ?", [account])
        return self.of(rows[0]["day"], account) if rows[0]["day"] else None

    # The sum

    def waiting(self, account, day):
        """Money that came in until the end of this day, and that was not booked or sent back by then."""
        return self.database.rows("SELECT COALESCE(SUM(pence), 0) AS held FROM bank_lines WHERE account = ? AND way = 'In' AND day <= ? AND (settled IS NULL OR settled > ?)",
                                  [account, f"{day}", f"{day}"])[0]["held"]

    def _came_in(self, day, account, where, values=()):
        """Our own payments into this account. Of one that came back, only what the bank has not taken out again."""
        rows = self.tool.payments.all(f"sent_on <= ? AND source = 'Own' AND state IN ('{p.SENT}', '{p.CAME_BACK}') AND {where}", [f"{day}", *values])
        return sum(row["amount"] - row["not_paid"] if row["state"] == p.SENT else self.tool.matching.there(row, account, day) for row in rows)

    def _came_back(self, day, account, where="1", values=()):
        """Payments from this account whose money is back, and does not wait any more."""
        rows = self.database.rows(f"SELECT pence FROM bank_lines JOIN payments ON payment = number WHERE account = ? AND from_account = account AND way = 'In' AND step = 'Came back' AND settled <= ? AND {where}", [account, f"{day}", *values])
        return sum(row["pence"] for row in rows)

    def _sent(self, day, where, values):
        return sum(row["amount"] - row["not_paid"] for row in self.tool.payments.all(f"sent_on <= ? AND state IN ('{p.SENT}', '{p.CAME_BACK}') AND {where}", [f"{day}", *values]))

    def top_up_there(self, day):
        """What Fernhaven added, less what was taken back and what stays for good."""
        gone = self.database.rows("SELECT COALESCE(SUM(written_off), 0) AS gone FROM differences WHERE closed <= ?", [f"{day}"])[0]["gone"]
        taken = self._sent(day, "kind = ?", [own.TAKE_BACK]) - self._came_back(day, p.CLIENTS_MONEY, "kind = ?", [own.TAKE_BACK])
        return self._came_in(day, p.CLIENTS_MONEY, "kind = ?", [own.TOP_UP]) - taken - gone

    def parts(self, account, day):
        waiting = {WAITING: self.waiting(account, day)}
        if account == p.CLIENTS_MONEY:
            pots = self.tool.core.pots(day)
            return {words: pots[pot] for pot, words in POTS.items()} | waiting | {TOP_UP: self.top_up_there(day)} | self._to_pay_again(day)
        number = self.tool.payees.get("fernhaven")["account_number"]
        return {START: OPENING[account], OWN_IN: self._came_in(day, account, "account_number = ?", [number]) + self._came_back(day, account), OWN_OUT: -self._sent(day, "from_account = ?", [account])} | waiting

    def _to_pay_again(self, day):
        """Charges, tax and money sent back that did not arrive. Core admin's pots do not hold them any more, so they are counted here until they are paid again.
        What Fernhaven owes the clients' account counts below zero. Money from the clients' account that came back is not here, because its bank line waits."""
        left, clients = 0, self.tool.payees.get("clients")["account_number"]
        for row in self.tool.payments.all(f"source = 'Own' AND kind NOT IN (?, ?) AND sent_on <= ? AND state IN ('{p.SENT}', '{p.CAME_BACK}')", [own.TOP_UP, own.TAKE_BACK, f"{day}"]):
            earlier, missing = self.tool.own.money_of(row), row["not_paid"]
            if row["from_account"] == p.CLIENTS_MONEY:
                left += missing - (row["amount"] if earlier and earlier["state"] == p.SENT else 0)
            elif row["account_number"] == clients:
                missing += row["amount"] - self.tool.matching.there(row, p.CLIENTS_MONEY, day) if row["state"] == p.CAME_BACK else 0
                left -= missing - (row["amount"] if earlier else 0)
        return {AGAIN: left} if left else {}

    def work_out(self, day, now):
        for account in OPENING:
            self._work_out(account, day, now)

    def _work_out(self, account, day, now):
        parts, there = self.parts(account, day), self.tool.matching.closing(account, day)
        should = sum(parts.values())
        gap = there - should
        differences = self.tool.differences
        known = [row for row in differences.open_ones(account=account) if row["kind"] != d.UNEXPLAINED]
        rest = gap - sum(row["effect"] for row in known)
        lines = OPENING[account] + sum(signed(line) for line in self.tool.matching.lines("account = ? AND day > '2026-12-31' AND day <= ?", [account, f"{day}"]))
        old = next(iter(differences.open_ones(kind=d.UNEXPLAINED, account=account)), None)
        with self.database.change() as db:
            if not rest and lines == there:
                if old:
                    differences.close(db, old, now, "The missing or wrong line is found")
            elif old:
                differences.change(db, old, now, rest, lines_missing=there - lines)
            else:
                differences.open(db, now, d.UNEXPLAINED, account, day, rest, why=say("stop_unexplained", now, account=account, amount=pounds(abs(rest or there - lines))), lines_missing=there - lines)
            explained = [[row["number"], row["kind"], row["effect"]] for row in map(dict, db.execute("SELECT * FROM differences WHERE closed IS NULL AND account = ? AND kind NOT IN (7, 8) ORDER BY number", [account]))]
            db.execute("INSERT OR REPLACE INTO balances VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [f"{day}", account, json.dumps(parts), should, there, gap, json.dumps(explained), f"{now:%Y-%m-%d %H:%M}"])
            self.record.add(db, now, CODE, "Balance checked", f"{account}, {day}", should=money(should), there=money(there), gap=money(gap))

    # The top-up

    def needed(self):
        """Only the differences where the clients' account holds too little. A top-up that is still on its way is not one of them."""
        return top_up_needed([row["effect"] for row in self.tool.differences.open_ones(account=p.CLIENTS_MONEY) if row["kind"] != d.NOT_THERE_YET])

    def top_up(self, now):
        """Prepares one payment to add what is missing, or to take back what is not needed any more. An older one that nobody sent, and that does not fit any more, falls away."""
        needed, lines = self.needed(), self._why()
        with self.database.change() as db:
            rows = [dict(row) for row in db.execute(f"SELECT * FROM payments WHERE kind IN (?, ?) AND state IN ({', '.join('?' * len(UNSENT))})", [own.TOP_UP, own.TAKE_BACK, *UNSENT])]
        on_the_way = sum(row["amount"] * (1 if row["kind"] == own.TOP_UP else -1) for row in self.tool.payments.all("kind IN (?, ?) AND state = ?", [own.TOP_UP, own.TAKE_BACK, p.NO_ANSWER]))
        missing = needed - self.top_up_there(now.date()) - on_the_way
        kind = own.TOP_UP if missing > 0 else own.TAKE_BACK
        if len(rows) == bool(missing) and all(row["kind"] == kind and row["amount"] == abs(missing) for row in rows):
            return
        with self.database.change() as db:
            for row in rows:
                self.tool.payments.change(db, row["number"], state=p.CANCELLED, list=None, why="Another amount is needed now.")
                self.record.add(db, now, CODE, "Falls away, another amount is needed", row["number"])
                self.tool.lists.left(db, row, now)
            if missing:
                count = db.execute("SELECT COUNT(*) FROM own_sums WHERE reason LIKE 'top-up %'").fetchone()[0]
                steps = lines + [("Already added by Fernhaven", -(needed - missing))] if needed != missing else lines
                self.tool.own.prepare(db, now, kind, abs(missing), f"top-up {count + 1}", steps, self.tool.payees.get("clients" if missing > 0 else "fernhaven"), p.FERNHAVEN if missing > 0 else p.CLIENTS_MONEY)

    def _why(self):
        return [(f"{row['number']}, {d.WORDS[row['kind']]}" + (f", {row['payment']}" if row["payment"] else ""), -row["effect"])
                for row in self.tool.differences.open_ones(account=p.CLIENTS_MONEY) if row["effect"] < 0 and row["kind"] != d.NOT_THERE_YET]
