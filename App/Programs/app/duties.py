"""Our own payments that code prepares on the right day: charges, tax for HMRC, and the claim for tax relief. A person approves each one."""
import csv
import io
import json
from datetime import date, timedelta

from app import own, sums
from app import payments as p
from app.alone import BOOK
from app.dates import in_words
from app.exact import money, pounds
from app.exchange import save
from app.texts import say

CLAIM_PREPARED, CLAIM_SENT, CLAIM_PAID = "Needs an approval", "Sent to HMRC", "Arrived and shared"


class Duties:
    def __init__(self, tool):
        self.tool, self.database, self.record = tool, tool.database, tool.record
        self.outbox = tool.folder / "practice-outbox"
        self.database.make("CREATE TABLE IF NOT EXISTS relief (line TEXT PRIMARY KEY, client_id TEXT, paid INTEGER, relief INTEGER, arrived TEXT, claim TEXT)",
                           "CREATE TABLE IF NOT EXISTS claims (number TEXT PRIMARY KEY, month_end TEXT UNIQUE, total INTEGER, state TEXT, approved_by TEXT, sent_on TEXT, received_on TEXT)")

    def prepare(self, now, matched=None):
        """On the morning of a working day. The tax waits until the bank's files of the whole tax month are matched, because then it is sure what was sent."""
        yesterday = self.tool.days.add_working_days(now.date(), -1)
        self._charges(yesterday, now)
        month_end = sums.tax_month(now.date())[0] - timedelta(1)
        if matched and matched >= self.tool.days.last_working_day(month_end) and month_end >= self.tool.first_day:
            self._tax(month_end, now)
            self._claim(month_end, now)

    def _charges(self, day, now):
        """The working day after the monthly run: the whole pot, less what is in another payment that is not finished. Refused charges that nobody
        prepared again are in this payment. If we gave more back than we took, it goes the other way."""
        reason = f"charges {day}"
        if not self.tool.core.charges_run_on(day) or self.database.rows("SELECT 1 FROM own_sums WHERE reason = ?", [reason]):
            return
        in_the_pot = [row for row in self.tool.payments.all("source = 'Own' AND kind = ?", [own.CHARGES]) if not self.tool.own.money_of(row)]
        others = [(f"Already in {row['number']}", -row["amount"] if row["from_account"] == p.CLIENTS_MONEY else row["amount"]) for row in in_the_pot
                  if row["state"] in own.NOT_FINISHED or (row["sent_on"] or "") > f"{day}"]
        left = self.tool.core.pots(day)["charges"] + sum(amount for _, amount in others)
        to = self.tool.payees.get("fernhaven" if left > 0 else "clients")
        with self.database.change() as db:
            number = left and self.tool.own.prepare(db, now, own.CHARGES, abs(left), reason, self.tool.core.charges_in_the_pot(day) + others, to, p.CLIENTS_MONEY if left > 0 else p.FERNHAVEN)
            for row in in_the_pot:
                if self.tool.own.can_prepare_again(row):
                    self.tool.own.goes_with(db, row["number"], number or None)

    # Tax

    def tax_lines(self, month_end):
        """Every payment number with tax that was sent in this tax month, each number once. One that came back later still counts."""
        first, last = sums.tax_month(month_end)
        return [row for row in self.tool.payments.all("source = ? AND tax > 0 AND sent_on BETWEEN ? AND ? AND state IN (?, ?)", ["Core admin", f"{first}", f"{last}", p.SENT, p.CAME_BACK])]

    def _tax(self, month_end, now):
        rows = self.tax_lines(month_end)
        total = sum(row["tax"] for row in rows)
        if total:
            steps = [(f"{row['number']}, {row['client']}, sent on {in_words(date.fromisoformat(row['sent_on']))}", row["tax"]) for row in rows]
            with self.database.change() as db:
                self.tool.own.prepare(db, now, own.TAX, total, f"tax {month_end}", steps, self.tool.payees.get("hmrc"), due=sums.tax_due(month_end, self.tool.days))

    # Tax relief

    def relief_for(self, line, client_id):
        """A client pays 80 pounds into the pension, and 100 go in."""
        return sums.tax_relief(line["pence"], date.fromisoformat(line["day"])) if self.tool.core.account(client_id)["product"] == "Personal Pension" else 0

    @staticmethod
    def expect_relief(db, line, client_id, relief):
        if relief:
            db.execute("INSERT OR IGNORE INTO relief VALUES (?, ?, ?, ?, ?, NULL)", [line["line"], client_id, line["pence"], relief, line["day"]])

    def expected(self, until):
        """What was not claimed yet."""
        return self.database.rows("SELECT * FROM relief WHERE claim IS NULL AND arrived <= ? ORDER BY arrived, line", [f"{until}"])

    def _claim(self, month_end, now):
        rows = self.expected(month_end)
        total = sum(row["relief"] for row in rows)
        if total < sums.smallest_claim(month_end) or self.database.rows("SELECT 1 FROM claims WHERE month_end = ?", [f"{month_end}"]):
            return
        with self.database.change() as db:
            number = f"C-{db.execute('SELECT COUNT(*) FROM claims').fetchone()[0] + 1:04}"
            db.execute("INSERT INTO claims (number, month_end, total, state) VALUES (?, ?, ?, ?)", [number, f"{month_end}", total, CLAIM_PREPARED])
            db.executemany("UPDATE relief SET claim = ? WHERE line = ?", [(number, row["line"]) for row in rows])
            self.record.add(db, now, "The tool", "Claim for tax relief prepared", number, amount=money(total))

    def claims(self):
        return self.database.rows("SELECT * FROM claims ORDER BY number")

    def claim(self, number):
        return next((row for row in self.claims() if row["number"] == number), None)

    def claim_lines(self, number):
        return self.database.rows("SELECT * FROM relief WHERE claim = ? ORDER BY arrived, line", [number])

    def approve_claim(self, number, by, job, now):
        """The Payments Manager. It goes into the practice outbox and nowhere else."""
        claim = self.claim(number)
        if job != own.PM or not claim or claim["state"] != CLAIM_PREPARED:
            raise own.NotAllowed(say("already_done", now))
        self.outbox.mkdir(exist_ok=True)
        lines = io.StringIO()
        csv.writer(lines).writerows([["Claim", "Client ID", "Paid by the client", "Relief"], *([number, row["client_id"], money(row["paid"]), money(row["relief"])] for row in self.claim_lines(number))])
        save(self.outbox / f"claim-{number}.csv", lines.getvalue())
        with self.database.change() as db:
            db.execute("UPDATE claims SET state = ?, approved_by = ?, sent_on = ? WHERE number = ?", [CLAIM_SENT, by, f"{now.date()}", number])
            self.record.add(db, now, by, "Claim approved and sent", number, amount=money(claim["total"]))

    def relief(self, line, now):
        """HMRC's money with the number of a claim and the same total is shared among the accounts alone."""
        fixed = self.tool.payees.get("hmrc")
        claim = next((row for row in self.claims() if row["number"] in line["reference"].split()), None)
        if (line["sort_code"], line["account_number"]) != (fixed["sort_code"], fixed["account_number"]) or not claim or claim["state"] != CLAIM_SENT or claim["total"] != line["pence"] or not self.tool.alone.may(BOOK):
            return False
        parts = [(row["client_id"], row["relief"]) for row in self.claim_lines(claim["number"])]
        self.tool.core.relief_arrived(line["line"], parts, now)
        with self.database.change() as db:
            self.tool.matching._result(db, line, now, "Booked", f"Tax relief for claim {claim['number']}, shared among {len(parts)} account{'' if len(parts) == 1 else 's'}", now.date())
            db.execute("UPDATE claims SET state = ?, received_on = ? WHERE number = ?", [CLAIM_PAID, f"{now.date()}", claim["number"]])
            self.tool.alone.done(db, BOOK, now, f"Shared {pounds(line['pence'])} of tax relief among {len(parts)} accounts", line["line"], f"Claim {claim['number']}", "The claim number and the same total")
            self.record.add(db, now, "The tool", "Tax relief shared", claim["number"], parts=json.dumps([[client, money(amount)] for client, amount in parts]))
        return True
