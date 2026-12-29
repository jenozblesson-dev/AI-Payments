"""The practice bank. A made-up bank for a made-up company: no real bank, and no real money.

It is a program of its own. It shares no code and no database with the payments tool. The two only put files into one folder:

    bank-exchange/to-bank      practice-time.txt, list-*.csv, names-*.csv, fund-net-*.csv, plan-*.csv
    bank-exchange/from-bank    practice-time.txt, answer-*.csv, names-*.csv, clients-DAY.csv, fernhaven-DAY.csv

It also plays the fund managers, who pay or take one net amount at the end of each working day.
Without a plan it makes no mistake. Start it with: python practice-bank/bank.py
With --page and a port it also has one page, on which a made-up client pays in. The money arrives at once, in from-bank/paid-in-*.csv,
and stands in the file of the day too, with the same number. Only the linked practice copies use this.
"""
import argparse
import csv
import json
import os
import threading
import time
import zlib
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import cache
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import openpyxl

HERE = Path(__file__).resolve().parent
BANK_FILE = HERE.parent / "data" / "practice-bank.xlsx"
FIRST_DAY = date(2027, 1, 4)
FILE_TIME = 7  # o'clock, on the next working day
HOLIDAYS = {"2027-01-01", "2027-03-26", "2027-03-29", "2027-05-03", "2027-05-31", "2027-08-30", "2027-12-27", "2027-12-28",
            "2028-01-03", "2028-04-14", "2028-04-17", "2028-05-01", "2028-05-29", "2028-08-28", "2028-12-25", "2028-12-26",
            "2029-01-01", "2029-03-30", "2029-04-02", "2029-05-07", "2029-05-28", "2029-08-27", "2029-12-25", "2029-12-26"}
DAY_COLUMNS = ["Line", "Date", "In or out", "Pounds", "Name of the other side", "Sort code", "Account number", "Reference", "Text from the bank"]
FUND_MANAGERS = ("Fund managers settlement", "ZZ-00-07", "40000001")
THE_BANK = ("Bank", "ZZ-00-09", "90000001")
PATIENCE = 2  # seconds
MOST_IN = 1_000_000  # pounds, for one payment on the page
ONE_AT_A_TIME = threading.Lock()  # the page and the bank's own work use the same saved file
LETTER = {"CLIENTS": "C", "FERNHAVEN": "F"}


def is_working_day(day):
    return day.weekday() < 5 and f"{day}" not in HOLIDAYS


def next_working_day(day):
    day += timedelta(1)
    while not is_working_day(day):
        day += timedelta(1)
    return day


@cache
def sheet(name):
    """Read once. Nobody changes this file while the bank is open."""
    book = openpyxl.load_workbook(BANK_FILE, read_only=True, data_only=True)
    heading, *rows = book[name].iter_rows(values_only=True)
    book.close()
    return [dict(zip(heading, row)) for row in rows if row[0]]


def read(file):
    with open(file, newline="", encoding="utf-8") as opened:
        return list(csv.DictReader(opened))


def write(file, text):
    """The other side never sees half a file."""
    half = file.with_name(file.name + ".half")
    half.write_text(text, encoding="utf-8", newline="")
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return os.replace(half, file)
        except PermissionError:  # Windows refuses a file for a moment while another program has it open
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def write_rows(file, heading, rows):
    write(file, "".join(",".join(f'"{cell}"' if "," in f"{cell}" else f"{cell}" for cell in row) + "\r\n" for row in [heading, *rows]))


class Bank:
    def __init__(self, exchange, data):
        self.to, self.back = Path(exchange) / "to-bank", Path(exchange) / "from-bank"
        name = self.to / "exchange-id.txt"  # a new test copy has a new name, so the bank starts again with it
        Path(data).mkdir(parents=True, exist_ok=True)
        self.saved = Path(data) / f"{name.read_text().strip() if name.exists() else 'bank'}.json"
        self.own, self.holders = {}, {}
        for row in sheet("Own accounts"):
            self.own[row["Account number"]] = row
        for row in sheet("Account holders"):
            self.holders[row["Sort code"], row["Account number"]] = row
        clients, fernhaven = (row for row in self.own.values() if row["Balance on 31 December 2026 (pounds)"] is not None)
        self.accounts = {"CLIENTS": clients, "FERNHAVEN": fernhaven}
        self.state = json.loads(self.saved.read_text(encoding="utf-8")) if self.saved.exists() else {
            "balances": {name: str(row["Balance on 31 December 2026 (pounds)"]) for name, row in self.accounts.items()},
            "handled": [], "lists": [], "paid": {}, "plans": [], "lines": [], "next_day": f"{FIRST_DAY}", "waiting_files": []}

    def work(self):
        """Handles every new file, ends each day that is over, and saves. Repeating it changes nothing."""
        if not (self.to / "practice-time.txt").exists():
            return
        now = datetime.fromisoformat((self.to / "practice-time.txt").read_text().strip())
        for kind, handle in (("plan", self._plan), ("names", self._names), ("list", self._list)):
            for file in sorted(self.to.glob(f"{kind}-*.csv")):
                if file.name not in self.state["handled"]:
                    handle(file, now)
                    self.state["handled"].append(file.name)
        day = date.fromisoformat(self.state["next_day"])
        while now >= datetime.combine(next_working_day(day), datetime.min.time()).replace(hour=FILE_TIME):
            self._end_day(day)
            day = next_working_day(day)
            self.state["next_day"] = f"{day}"
        write(self.saved, json.dumps(self.state, indent=1))
        write(self.back / "practice-time.txt", f"{now:%Y-%m-%dT%H:%M}")

    # Questions and lists

    def _plan(self, file, now):
        self.state["plans"] += read(file)

    def _planned(self, mistake, **fits):
        for plan in self.state["plans"]:
            if plan["Mistake"] == mistake and all(plan[key] == value for key, value in fits.items()):
                self.state["plans"].remove(plan)
                return plan
        return None

    def _names(self, file, now):
        write_rows(self.back / file.name, ["Question", "Answer"], [(row["Question"], self._name_check(row)) for row in read(file)])

    def _name_check(self, asked):
        holder = self.holders.get((asked["Sort code"], asked["Account number"]))
        if not holder:
            return "Cannot check"
        answer = holder["Answer to the name in our record"]
        return "Not a match" if answer == "Match" and asked["Name"].casefold() != holder["Name at the bank"].casefold() else answer

    def _list(self, file, now):
        rows, answers = read(file), []
        known = rows and rows[0]["List"] in self.state["lists"]
        for row in rows:
            answer, reason = ("Refused", "LIST ALREADY RECEIVED") if known else self._pay(row, now.date())
            if answer:
                answers.append((row["List"], row["Payment"], answer, reason, f"{now:%Y-%m-%d %H:%M}"))
        self.state["lists"] += [rows[0]["List"]] if rows and not known else []
        if answers:
            write_rows(self.back / f"answer-{file.name.removeprefix('list-')}", ["List", "Payment", "Answer", "Reason", "At"], answers)

    def _pay(self, row, day):
        """Gives the answer. Nothing at all when no answer was planned."""
        number = row["Payment"]
        if number in self.state["paid"]:
            return "Refused", "PAYMENT ALREADY PAID"
        refused = self._planned("Refuse", Payment=number)
        if refused:
            return "Refused", refused["Text"] or "REFUSED"
        if self._planned("No answer, not paid", Payment=number):
            return None, None
        silent = self._planned("No answer, but paid", Payment=number)
        amount, account = self._planned("Another amount", Payment=number), self._planned("Another account", Payment=number)
        paid = row | {"Pounds": amount["Pounds"] if amount else row["Pounds"], "Sort code": account and account["Sort code"] or row["Sort code"],
                      "Account number": account["Account number"] if account else row["Account number"]}
        self.state["paid"][number] = paid
        day = f"{next_working_day(day) if self._planned('A line too few', Payment=number) else day}"
        for _ in range(2 if self._planned("Pay twice", Payment=number) else 1):
            self._move(paid, day)
        return (None, None) if silent else ("Accepted", "")

    def _move(self, paid, day):
        """Out of one account. When the money goes to our other account, also into that one."""
        source = self.accounts[paid["From account"]]
        self._line(paid["From account"], day, "Out", paid["Pounds"], (paid["Name"], paid["Sort code"], paid["Account number"]), paid["Reference"])
        for name, own in self.accounts.items():
            if own["Account number"] == paid["Account number"]:
                self._line(name, day, "In", paid["Pounds"], (source["Name"], source["Sort code"], source["Account number"]), paid["Reference"])

    def _line(self, account, day, way, pounds, other, reference, text=""):
        self.state["lines"].append([account, day, way, f"{Decimal(pounds):.2f}", *other, reference, text])

    def pay_in(self, name, pounds, reference):
        """A client pays in on the page. Gives the number of the bank line."""
        day = datetime.fromisoformat((self.to / "practice-time.txt").read_text().strip()).date()
        side = next(((sort_code, account) for (sort_code, account), row in self.holders.items() if row["Name at the bank"].casefold() == name.casefold()),
                    ("ZZ-00-05", f"7{zlib.crc32(name.casefold().encode()) % 10_000_000:07}"))
        number = f"BL-T-{day:%y%m%d}-{sum(len(line) > 9 for line in self.state['lines']) + 1:03}"
        self._line("CLIENTS", f"{day}", "In", pounds, (name, *side), reference)
        self.state["lines"][-1].append(number)
        write(self.saved, json.dumps(self.state, indent=1))
        write_rows(self.back / f"paid-in-{number}.csv", DAY_COLUMNS, [[number, *self.state["lines"][-1][1:9]]])
        return number

    # The end of a day

    def _end_day(self, day):
        self._planned_lines(f"{day}")
        self._fund_managers(f"{day}")
        for account, letter in LETTER.items():
            lines = [line for line in self.state["lines"] if line[0] == account and line[1] == f"{day}"]
            opening = Decimal(self.state["balances"][account])
            closing = opening + sum(Decimal(line[3]) * (1 if line[2] == "In" else -1) for line in lines)
            rows = [["OPENING", day, "", f"{opening:.2f}", account, "", "", "", ""]]
            rows += [[line[9] if len(line) > 9 else f"BL-{letter}-{day:%y%m%d}-{n:02}", *line[1:9]] for n, line in enumerate(lines, 1)]
            rows += [["CLOSING", day, "", f"{closing:.2f}", account, "", "", "", ""]]
            self.state["balances"][account] = f"{closing:.2f}"
            self.state["waiting_files"].append([f"{account.lower()}-{day}.csv", [[f"{cell}" for cell in row] for row in rows]])
        if self._planned("No file", Day=f"{day}"):
            return
        for name, rows in self.state["waiting_files"]:
            write_rows(self.back / name, DAY_COLUMNS, rows)
        self.state["waiting_files"] = []

    def _planned_lines(self, day):
        while plan := self._planned("Money from a sender", Day=day):
            self._line("CLIENTS", day, "In", plan["Pounds"], (plan["Name"], plan["Sort code"], plan["Account number"]), plan["Reference"], plan["Text"])
        while plan := self._planned("A returned payment", Day=day):
            paid = self.state["paid"].get(plan["Payment"])
            if paid:
                pounds, source = plan["Pounds"] or paid["Pounds"], self.accounts[paid["From account"]]
                self._line(paid["From account"], day, "In", pounds, (paid["Name"], paid["Sort code"], paid["Account number"]), paid["Reference"], plan["Text"])
                for name, own in self.accounts.items():  # it had arrived in our other account, so it leaves that one
                    if own["Account number"] == paid["Account number"]:
                        self._line(name, day, "Out", pounds, (source["Name"], source["Sort code"], source["Account number"]), paid["Reference"], plan["Text"])
        while plan := self._planned("A payment of its own", Day=day):
            self._line("CLIENTS", day, "Out", plan["Pounds"], (plan["Name"], plan["Sort code"], plan["Account number"]), plan["Reference"], plan["Text"])
        while plan := self._planned("A charge", Day=day):
            self._line("CLIENTS", day, "Out", plan["Pounds"], THE_BANK, plan["Reference"] or "BANK CHARGE", plan["Text"])

    def _fund_managers(self, day):
        file = self.to / f"fund-net-{day}.csv"
        net = Decimal(read(file)[0]["Pounds"]) if file.exists() else Decimal(0)
        other = self._planned("Another amount", Payment="FUND NET", Day=day)
        net = Decimal(other["Pounds"]) if other else net
        if net:
            self._line("CLIENTS", day, "In" if net > 0 else "Out", abs(net), FUND_MANAGERS, "FUND NET")


STATIC = HERE.parent / "app" / "static"  # the common look of the staff tools. The app lies beside the bank
LOOK = {"/static/base.css": "text/css", "/static/staff.css": "text/css", "/static/payments.css": "text/css", "/static/logo-green.svg": "image/svg+xml"}
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>The practice bank</title>
<link rel="stylesheet" href="/static/base.css"><link rel="stylesheet" href="/static/staff.css"><link rel="stylesheet" href="/static/payments.css"><link rel="icon" href="/static/logo-green.svg"></head><body>
<a class="skip" href="#main">Go to the content</a>
<header><a class="brand" href="/"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>The practice bank</span></span></a></header>
<div class="desk alone"><main id="main" tabindex="-1"><h1>A client pays in</h1>
<p>Everything here is made up. No real bank, and no real money.</p>
{said}<section class="box mist small"><form method="post" action="/"><label>Name of the sender<input name="name" maxlength="70" required value="{name}"></label>
<label>Pounds<input name="pounds" inputmode="decimal" required value="{pounds}"></label>
<label>Reference (the client number, such as FW2001)<input name="reference" maxlength="35" value="{reference}"></label><button>Pay in</button></form></section></main></div>
<footer>Made-up company, data and bank. Personal project.</footer></body></html>"""


def page(port, exchange, data):
    """The bank's one page. Only this computer can open it."""
    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_):
            """Nothing is logged."""

        def answer(self, status, said="", **typed):
            text = PAGE.format(said=f'<p class="message" role="status">{escape(said)}</p>' if said else "", **{name: escape(typed.get(name, "")) for name in ("name", "pounds", "reference")}) if status == 200 else "Not here"
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

        def is_ours(self):
            """Another website that is open in the same browser cannot use this page."""
            ours = [f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")]
            return self.headers["Host"] in ours and self.headers.get("Origin", f"http://{ours[0]}") in [f"http://{one}" for one in ours]

        def do_GET(self):
            if self.is_ours() and self.path in LOOK:
                self.send_response(200)
                self.send_header("Content-Type", LOOK[self.path])
                self.end_headers()
                return self.wfile.write((STATIC / self.path.rpartition("/")[2]).read_bytes())
            self.answer(200 if self.is_ours() and self.path == "/" else 403)

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if not self.is_ours() or size > 5000:
                return self.answer(403)
            sent = parse_qs(self.rfile.read(size).decode("utf-8", "replace"))
            name, pounds, reference = (" ".join(sent.get(one, [""])[0].replace('"', "").split()) for one in ("name", "pounds", "reference"))
            try:
                amount = Decimal(pounds.replace(",", ""))
                right = amount.is_finite() and 0 < amount <= MOST_IN and amount == round(amount, 2) and 0 < len(name) <= 70 and len(reference) <= 35
            except InvalidOperation:
                right = False
            if not right:
                return self.answer(200, "Nothing was paid. Please give a name, and an amount such as 1500.00.", name=name, pounds=pounds, reference=reference)
            try:
                with ONE_AT_A_TIME:
                    Bank(exchange, data).pay_in(name, amount, reference)
            except OSError:
                return self.answer(200, "Nothing was paid. Please start the payments app first, then try again.", name=name, pounds=pounds, reference=reference)
            self.answer(200, f"{amount:,.2f} pounds from {name} arrived in the clients' account.")

    return ThreadingHTTPServer(("127.0.0.1", port), Page)


def main():
    ask = argparse.ArgumentParser(description="The practice bank of Fernhaven Wealth. Everything in it is made up.")
    ask.add_argument("--exchange", type=Path, help="one exchange folder. Without it: the one of the real data and the one of the test copy")
    ask.add_argument("--data", type=Path, default=HERE / "bank-data")
    ask.add_argument("--once", action="store_true", help="work once, and then stop")
    ask.add_argument("--page", type=int, metavar="PORT", help="a page on this port, on which a made-up client pays in")
    chosen = ask.parse_args()
    folders = [chosen.exchange] if chosen.exchange else [HERE.parent / "app-data" / "bank-exchange", HERE.parent / "app-data" / "test-copy" / "bank-exchange"]
    if chosen.page:
        threading.Thread(target=page(chosen.page, folders[0], chosen.data).serve_forever, daemon=True).start()
    if not chosen.once:
        print("The practice bank is open. Close this window to close the bank.", flush=True)
    while True:
        for folder in folders:
            if (folder / "to-bank").exists():
                try:
                    with ONE_AT_A_TIME:
                        Bank(folder, chosen.data).work()
                except OSError as problem:  # the other side is writing at this moment, or the test copy is being made new
                    print(f"Trying again: {problem}", flush=True)
        if chosen.once:
            return
        time.sleep(0.3)


if __name__ == "__main__":
    main()
