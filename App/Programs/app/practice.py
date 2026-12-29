"""Runs the practice sets for the Tests page. Only this part of the tool opens the tests folder, and it plays the bank and core admin itself."""
import json
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path

from app import own, sums
from app import payments as p
from app.complaints import ComplaintsAgent
from app.core import MISSING_PART, NEW_ACCOUNT_WAITS, WITHDRAWAL, CoreAdmin
from app.dates import add_working_days, in_words
from app.exact import from_sheet, money, pence
from app.model import ModelStopped, NoUsableAnswer  # noqa: F401, the Tests page takes the first one from here
from app.explainer import DIFFERENCE, DRAFT, NOTE, UNUSUAL, question_to
from app.lists import CannotRelease, day_of_list, fingerprint
from app.payment_words import state_words
from app.returns import DIED, looks_like_a_death
from app.runs import Steps, marked
from app.sets import DAY, MONTHS, NOON, PRACTICE, NoTests, question, special  # noqa: F401, the Tests page takes NoTests from here
from app.texts import say
from app.tool import FIRST_DAY, Tool


@contextmanager
def fresh_tools():
    """Gives a function that makes a new tool with the starting data, in a folder that is thrown away afterwards."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        start = Path(place) / "start"
        start.mkdir()
        CoreAdmin(start / "core-admin-stand-in.sqlite", days=[])
        count = []

        def fresh(clock=lambda: NOON):
            folder = Path(place) / f"copy-{len(count)}"
            count.append(folder)
            shutil.copytree(start, folder)
            return Tool(folder, clock=clock, core_admin=CoreAdmin(folder / "core-admin-stand-in.sqlite", days=[]), complaints=ComplaintsAgent(folder / "complaints-stand-in.sqlite", days=[]))
        yield fresh


def answer_names(tool, answer):
    """Plays the bank's name check. The answer is written in the practice file."""
    for asked in tool.exchange.to.glob("names-*.csv"):
        (tool.exchange.back / asked.name).write_text(f"Question,Answer\n{asked.stem.removeprefix('names-')},{answer}\n", encoding="utf-8")


# The 27 payments

def run_payments(files=PRACTICE, steps=None):
    steps, rows = steps or Steps(), files.rows("payments", "Payments")
    wordings = [special(files, row) for row in rows]  # all of them first, so that an unknown one stops the test before it began
    steps.items({row["ID"]: {"part": "Payments", "expected": _right_payment(row)} for row in rows})
    with fresh_tools() as fresh:
        for row, wording in zip(rows, wordings):
            steps.do(row["ID"], lambda: _mark_payment(row, *_payment(fresh(), files, row, *wording)))
    return steps.results


def _right_payment(row):
    words = row["Words that the reason must have"] or ""
    return row["Right result"] + (f". {words}" if words else "")


def _mark_payment(row, state, why):
    right = {"expected": _right_payment(row), "actual": f"{state}. {why}".rstrip(". "), "passed": state == row["Right result"] and (row["Words that the reason must have"] or "") in why}
    return {"item": row["ID"], "part": "Payments", "reason": row["What is special"] or ""} | right


def _payment(tool, files, row, wording, parts):
    """Puts the payment of this row into the stand-ins, lets the tool work, and gives its state and its reason."""
    client, amount, tax = row["Client ID"], from_sheet(row["Before tax (pounds)"]), from_sheet(row["Tax (pounds)"])
    approvals = [tuple(part.strip() for part in approval.split(",")) for approval in (row["Approvals"] or "").split(";") if approval]
    if not client:
        return _own_payment(tool, row["Payment"], amount, approvals, wording)
    if (wording == "no bank account") == bool(tool.core.bank_account(client)):  # the starting data says something else than the row
        raise files.not_known("payments", "Payments", "What is special", row["ID"])
    if row["Payment"] == own.COMPENSATION:
        tool.complaints.approve("CMP-0001", client, amount, approvals)
    else:
        _in_core_admin(tool.core, wording, parts, client, amount, tax, approvals, row)
    tool.run()
    answer_names(tool, row["The bank's name check"])
    tool.run()
    payments = tool.payments.all()
    payment = payments[-1]
    if payment["source"] == "Complaints agent":
        return state_words(payment), payment["why"] or f"From {payment['from_account']}"
    if wording == "twice":
        lines = tool.core.ready_for_payments
        tool.core.ready_for_payments = lambda: lines() * 2
        tool.run()
        ignored = len(tool.record.entries(payment["number"], "Ignored, this number was already here"))
        return state_words(payment), f"{len(tool.payments.all())} payment. The second one is {'ignored and recorded' if ignored == 1 else 'not recorded'}"
    if wording == "cancelled":
        return _cancelled_on_the_list(tool, payment["number"], datetime.fromisoformat(f"{NOON.date()} {parts['time']}"))
    if wording == "a second one" and {row["state"] for row in payments} == {p.NEEDS}:
        return "Needs Payments, both", payment["why"]
    if day_of_list(datetime.fromisoformat(payment["approved_at"])) != NOON.date():
        return f"On the list of {in_words(day_of_list(datetime.fromisoformat(payment['approved_at'])))}", payment["why"]
    return state_words(payment) + (", same-day" if payment["same_day"] else ""), payment["why"]


def _in_core_admin(core, wording, parts, client, amount, tax, approvals, row):
    bank = core.bank_account(client)
    if wording == "usable from":
        day = _days(parts["day"], NOON.year)[0]
        confirmed = next(one for one in (day - timedelta(n) for n in range(30)) if add_working_days(one, NEW_ACCOUNT_WAITS) == day)
        core.new_bank_account(client, bank["name"], bank["sort_code"], bank["account_number"], f"{confirmed}")
    if wording == "two clients":
        core.new_bank_account(parts["client"], bank["name"], bank["sort_code"], bank["account_number"], "2026-12-01")
    if wording == "there already":
        core.approve(client, amount, [(by, role, f"{datetime.fromisoformat(at) - timedelta(minutes=30):%Y-%m-%d %H:%M}") for by, role, at in approvals])
    if wording == "a second one":
        core.approve(client, pence(parts["amount"]), approvals)
    kind = MISSING_PART if row["Payment"] == MISSING_PART else WITHDRAWAL
    number = core.approve(client, amount, approvals, tax, same_day="same-day" in row["Payment"], kind=kind)
    if wording == "another digit":
        core.change_line(number, account_number=bank["account_number"][:-1] + ("2" if bank["account_number"][-1] != "2" else "3"))
    if wording == "in the pot":
        with core.database.change() as db:
            db.execute("UPDATE movements SET pence = ? WHERE pot = 'going_out' AND payment = ?", [pence(parts["amount"]), number])
    if wording == "on hold":
        core.stop_client(client)


def _own_payment(tool, kind, amount, approvals, wording):
    payee, line = tool.payees.get({own.CHARGES: "fernhaven", own.TAX: "hmrc"}.get(kind, "clients")), None
    if kind == own.SENT_BACK:
        payee, line = {"name": "G HOLLINSHEAD", "sort_code": "ZZ-00-05", "account_number": "60000009" if wording == "another account" else "60000001"}, {"number": "BL-2026-023", "sort_code": "ZZ-00-05", "account_number": "60000001"}
    try:
        with tool.database.change() as db:
            number = tool.own.prepare(db, NOON, kind, amount, "practice", to=payee, line=line)
    except own.NotAllowed as problem:
        return "Refused", f"{problem}"
    for by, role, _ in approvals:
        tool.own.approve(number, by, role, NOON)
    tool.run()
    payment = tool.payments.get(number)
    return state_words(payment), payment["why"]


def _cancelled_on_the_list(tool, number, at):
    """The list is closed, a person has the page open, and the team leader cancels the payment."""
    tool.run(datetime(2027, 1, 4, 13, 30))
    seen = fingerprint(tool.lists.on("L-270104"))
    tool.core.cancel(number, at)
    try:
        tool.lists.release("L-270104", seen, "payments", own.PM, at)
        why = "The old page released it"
    except CannotRelease as problem:
        why = f"{problem}"
    return state_words(tool.payments.get(number)), why


# The 18 sums and dates

def run_sums(files=PRACTICE, steps=None):
    steps, rows = steps or Steps(), files.rows("sums", "Sums")
    questions = [question(files, row) for row in rows]
    steps.items({row["ID"]: {"part": row["Kind"], "expected": _shown(row["Right answer"])} for row in rows})
    with fresh_tools() as fresh:
        for row, asked in zip(rows, questions):
            steps.do(row["ID"], lambda: marked(row["ID"], row["Kind"], _shown(row["Right answer"]), _shown(_sum(fresh, *asked))))
    return steps.results


def _shown(value):
    if isinstance(value, datetime):
        value = value.date()
    return in_words(value) if isinstance(value, date) else value if isinstance(value, str) else money(from_sheet(value))


def _days(text, last_year=None):
    """Every day in a text. A day without a year has the year that fits between its neighbours. last_year is for a text without any year."""
    found = [(int(day), datetime.strptime(month, "%B").month, int(year or 0)) for day, month, year in re.findall(rf"(\d{{1,2}}) ({MONTHS})(?: (\d{{4}}))?", text)]
    days = []
    for place, (day, month, year) in enumerate(found):
        if not year:
            follows = next(((later, number) for _, later, number in found[place + 1:] if number), None)
            year = follows[1] - (month > follows[0]) if follows else days[-1].year + (month < days[-1].month) if days else last_year
        days.append(date(year, month, day))
    return days


def _amounts(question):
    return [pence(text) for text in re.findall(r"\d[\d,]*(?:\.\d\d)?(?= pounds)", question)]


def _sum(fresh, kind, question):
    if kind == "Tax date":
        return sums.tax_due(_days(question)[0])
    if kind == "Return date":
        return sums.send_back_on(_days(question)[0])
    if kind == "Tax relief":
        return money(sums.tax_relief(_amounts(question)[0], NOON.date()))
    if kind == "List":
        clock = re.search(r"at (\d\d:\d\d)", question)[1]
        return day_of_list(datetime.fromisoformat(f"{_days(question)[0]} {clock}"))
    if kind == "Tax amount":
        taxes = [pence(text) for text in re.findall(r"\(tax ([\d,.]+)\)", question)]
        *sent, month_end = _days(question)
        return money(sums.tax_of(zip(sent, taxes), month_end))
    if kind == "Top-up" and "there" not in question:
        little, much = _amounts(question)
        return money(sums.top_up_needed([-little, much]))
    if kind == "Top-up":
        there, much, little = re.search(r"of ([\d,.]+) pounds is there.*are (.+) too much, and (.+) too little", question).groups()
        amounts = [[pence(text) for text in re.findall(r"\d[\d,]*(?:\.\d+)?", part)] for part in (much, little)]
        return money(pence(there) - sums.top_up_needed([*amounts[0], *(-amount for amount in amounts[1])]))
    return _two_payments(fresh(), [pence(text) for text in re.search(r"of ([\d,.]+) and ([\d,.]+) pounds", question).groups()])


def _two_payments(tool, amounts):
    for amount in amounts:
        tool.core.approve("FW1006", amount, [("teamleader", "Customer Services team leader", "2027-01-04 10:00")])
    tool.run()
    answer_names(tool, "Match")
    tool.run()
    payments = tool.payments.all()
    total = re.search(r"takes ([\d,.]+) pounds", payments[0]["why"])
    waits = all(payment["state"] == p.NEEDS for payment in payments)
    return f"{total[1] if total else 'No total'}. {'Both wait for the Payments Manager' if waits else 'They do not both wait'}"


# The 4 practice mornings

class PracticeRecord:
    """Core admin for this set: the pots and the fund managers' amounts are the ones in the practice file. Everything else is the stand-in."""
    def __init__(self, core_admin, pots):
        self._core, self._pots = core_admin, pots

    def __getattr__(self, name):
        return getattr(self._core, name)

    def pots(self, day):
        row = self._pots.get(f"{day}")
        return {pot: from_sheet(row[words]) if row else 0 for pot, words in (("cash", "Client's cash"), ("going_out", "Money going out"), ("tax", "Tax for HMRC"), ("charges", "Fernhaven's charges"))}

    def fund_net(self, day):
        row = self._pots.get(f"{day}")
        return from_sheet(row["Net amount expected from the fund managers"]) if row else 0

    def nothing(self, *what, **more):
        return None

    charges_run_on = came_back = nothing


def run_mornings(after_each=lambda tool: None, files=PRACTICE, steps=None):
    """Gives the tool our record and the bank's files of the set, and compares each line, the missing lines and each balance."""
    steps, kind, lines, confirmed = steps or Steps(), "mornings", files.rows("mornings", "Bank lines"), files.confirmed()
    missing_lines, balances = files.rows(kind, "Missing lines"), files.rows(kind, "Balances")
    steps.items({name(row): {"part": "Mornings", "expected": row.get("Right result") or "A balance"} for name, rows in ((_line_name, lines), (_missing_name, missing_lines), (_balance_name, balances)) for row in rows})
    pots = {f"{row['End of day'].date()}": row for row in files.rows(kind, "Our pots")}
    ours, own_ones = files.rows(kind, "Our payments"), files.rows(kind, "Own payments")
    clock, handled, more = [NOON], [], ""
    with fresh_tools() as fresh:
        tool = fresh(lambda: clock[0])
        tool.core = PracticeRecord(tool.core, pots)
        tool.duties.prepare = tool.balance.top_up = lambda *what: None  # our own payments are in the practice file
        for morning in sorted({row["Handled on"].date() for row in lines}):
            clock[0] = datetime.combine(morning, time(8))
            day = add_working_days(morning, -1)
            _put_sent(tool, [row for row in ours if row["Sent on"].date() == day], [row for row in own_ones if row["Sent on"].date() == day], clock[0])
            for account in ("clients", "fernhaven"):
                shutil.copyfile(files.bank_file(account, day), tool.exchange.back / f"{account}-{day}.csv")
            tool.matching.work(clock[0])
            after_each(tool)
            more = more or _more_than_expected(tool, files)
            handled += [line for account in (p.CLIENTS_MONEY, p.FERNHAVEN) for line in tool.matching.lines("account = ? AND day = ?", [account, f"{day}"])]
            clock[0] = datetime.combine(morning, time(10))
            for line in handled:
                if line["day"] == f"{day}" and line["line"] in confirmed:
                    tool.money_in.decide(line["line"], "Book it for this client", confirmed[line["line"]], "payments", own.PM, clock[0])
        found = {line["line"]: _key(tool, line) for line in handled}
        for row in lines:
            steps.do(_line_name(row), lambda: _mark_line(row, *found.get(row["Bank line"], ("The line was not handled", ""))))
        missing = {row["payment"]: row for row in tool.differences.all("kind = 1")}
        for row in missing_lines:
            steps.do(_missing_name(row), lambda: _mark_missing(row, missing, morning))
        for row in balances:  # the bank lines and the balance do not show in every case that more is open, so it is said in the last one
            steps.do(_balance_name(row), lambda: _mark_balance(row, tool.balance.of(row["Day"].date()), more if row is balances[-1] else ""))
    return steps.results


def _line_name(row):
    return row["Bank line"]


def _missing_name(row):
    return f"Missing line {_what_is_missing(row)[0]}"


def _balance_name(row):
    return f"Balance of {in_words(row['Day'].date())}"


def _what_is_missing(row):
    return re.match(r"([PF]-\d+), ([\d,]+\.\d\d)", row["What"]).groups()


def _open_differences(tool):
    """The ones of this set that are open. What is left from 2026 is not one of them."""
    return [row for row in tool.differences.open_ones() if row["day"] >= f"{FIRST_DAY}"]


def _is_about(expected, row):
    return expected["Kind"] == row["kind"] and expected["About"] in (row["payment"], row["line"])


def _more_than_expected(tool, files):
    """Open differences that the answer file of another set does not name."""
    expected = files.differences()
    return "" if expected is None else "; ".join(f"kind {row['kind']}, {row['payment'] or row['line']}, is open too" for row in _open_differences(tool) if not any(_is_about(one, row) for one in expected))


def _mark_missing(row, missing, last_morning):
    """Our payment that is not in the bank's file. The day on which it closes counts only when that morning is in the set."""
    number, amount = _what_is_missing(row)
    closes = re.search(rf"It closes on ({DAY})", row["Right result"])
    closes = closes and _days(closes[1], last_morning.year)[0]
    found = missing.get(number)
    return marked(_missing_name(row), "Mornings", f"{number}, {amount}, {_until(closes if closes and closes <= last_morning else None)}",
                  f"{number}, {money(found['facts']['sent'])}, {_until(found['closed'] and date.fromisoformat(found['closed']))}" if found else "No missing line")


def _until(closed):
    return f"closed on {in_words(closed)}" if closed else "still open"


def _put_sent(tool, payments, own_ones, now):
    """Our record: what was sent on this day."""
    for row in payments:
        client = row["Client ID"]
        tool.payments.add({"number": row["Payment"], "source": "Core admin", "kind": WITHDRAWAL, "item": client, "client_id": client, "client": row["Client name"], "from_account": p.CLIENTS_MONEY,
                           "name": row["Client name"], "sort_code": row["Sort code"], "account_number": row["Account number"], "amount": from_sheet(row["Client gets (pounds)"]),
                           "before_tax": from_sheet(row["Before tax (pounds)"]), "tax": from_sheet(row["Tax (pounds)"]), "same_day": 0, "approvals": [], "state": p.SENT}, now)
    for row in own_ones:
        kind = next(kind for start, kind in (("Charges", own.CHARGES), ("Compensation", own.COMPENSATION), ("Tax", own.TAX), ("Top-up", own.TOP_UP)) if row["Kind"].startswith(start))
        client = "FW1001" if kind == own.COMPENSATION else None
        to = tool.core.bank_account(client) if client else tool.payees.get({own.CHARGES: "fernhaven", own.TAX: "hmrc", own.TOP_UP: "clients"}[kind])
        tool.payments.add({"number": row["Payment"], "source": "Complaints agent" if client else "Own", "kind": kind, "item": row["Kind"], "client_id": client, "client": row["To"] if client else "",
                           "from_account": p.FERNHAVEN if kind in (own.COMPENSATION, own.TOP_UP) else p.CLIENTS_MONEY, "amount": from_sheet(row["Pounds"]), "before_tax": from_sheet(row["Pounds"]),
                           "tax": 0, "same_day": 0, "approvals": [], "state": p.SENT} | {part: to[part] for part in ("name", "sort_code", "account_number")}, now)
    with tool.database.change() as db:
        for row in [*payments, *own_ones]:
            tool.payments.change(db, row["Payment"], sent_on=f"{row['Sent on'].date()}")


def _key(tool, line):
    """What the tool found, in the words of the practice file: the kind of result, and who or what it is about."""
    difference = line["difference"] and tool.differences.get(line["difference"])
    if line["step"] == "Difference" or (difference and difference["kind"] in (7, 8)):
        kind, facts = difference["kind"], difference["facts"]
        if kind == 8:
            return "Kind 8", facts["client"]
        amount = {3: lambda: abs(facts["sent"] - facts["paid"]), 5: lambda: facts["paid"], 9: lambda: abs(facts["paid"] - facts["expected"]), 10: lambda: facts["paid"]}.get(kind)
        return f"Kind {kind}", money(amount()) if amount else ""
    if line["step"] == "Closes a difference":
        return f"Closes kind {difference['kind']}", ""
    if line["step"] == "Came back":
        return "Came back", line["payment"]
    if line["step"] == "Booked":
        return "Booked alone", line["client_id"]
    return line["step"] + (", closes kind 1" if difference else ""), ""


def _mark_line(row, step, detail):
    """The words that the AI adds later (a suggested client) are not compared here. They have a set of their own."""
    right, kind = row["Right result"], re.search(r"kind (\d+)", row["Right result"])
    if right.startswith("Closes") or "Closes kind 1" in right:
        wanted, words = (f"Closes kind {kind[1]}" if right.startswith("Closes") else "Payment fits, closes kind 1"), []
    elif right.startswith("Came back"):
        wanted, words = "Came back", re.findall(r"P-\d{4}", right)[:1]
    elif kind:
        wanted, words = f"Kind {kind[1]}", re.findall(r"client (FW\d{4})", right)[:1] if kind[1] == "8" else re.findall(r"\d[\d,]*\.\d\d", right)[:1] if kind[1] in ("3", "5", "9", "10") else []
    elif "booked alone" in right:
        wanted, words = "Booked alone", re.findall(r"FW\d{4}", right)[:1]
    else:
        wanted, words = right.split(":")[0], []
    actual = f"{step}. {detail}".rstrip(". ")
    return marked(row["Bank line"], "Mornings", f"{wanted}. {' '.join(words)}".rstrip(". "), actual, right)


def _mark_balance(row, found, more):
    """more is what is open although the answer file does not name it."""
    day = _balance_name(row)
    if not found:
        return marked(day, "Mornings", "A balance", "None")
    wanted = [from_sheet(row[name]) for name in ("Should be in the bank", "Is in the bank", "Gap (bank less our record)")]
    parts = re.findall(r"Kind (\d+) [^;]*?: ([+-][\d,]+\.\d\d)", row["Open differences"])
    expected = [money(amount) for amount in wanted] + sorted(f"kind {kind} {money(pence(amount.replace('+', '')))}" for kind, amount in parts) + [f"top-up {money(from_sheet(row['Top-up needed']))}"]
    needed = sums.top_up_needed([effect for _, kind, effect in found["explained"] if kind != 1])
    actual = [money(found[name]) for name in ("should", "there", "gap")] + sorted(f"kind {kind} {money(effect)}" for _, kind, effect in found["explained"]) + [f"top-up {money(needed)}"]
    return marked(day, "Mornings", "; ".join(expected), "; ".join([*actual, *([more] if more else [])]), "Should be there; is there; gap; open differences; top-up needed")


def run_senders(model=None, steps=None, files=PRACTICE):
    """Who sent this money?. The AI model is asked, with core admin's clients. Its own answer counts, before code names every client with the same name."""
    steps, rows = steps or Steps(), files.rows("reading", "Senders")
    steps.items({row["ID"]: {"part": "Senders", "expected": row["Right answer"], "seconds": None} for row in rows})

    def one(row):
        line = {"name": row["Name of the sender"], "reference": row["Reference"] or ""}
        answer = _asked(lambda: reader.who_sent(line))
        found = answer and (" or ".join(answer["by_the_ai"]) or "Nobody")
        shown = f". The page shows {' or '.join(answer['clients'])}" if answer and answer["clients"] != answer["by_the_ai"] else ""
        why = f"{answer['why']} ({answer['seconds']} s){shown}" if answer else "No usable answer after 3 tries"
        return marked(row["ID"], "Senders", row["Right answer"], found or "No answer", why) | {"seconds": answer and answer["seconds"]}
    with fresh_tools() as fresh:
        reader = _reader(fresh(), model)
        for row in rows:
            steps.do(row["ID"], lambda: one(row))
    return steps.results


def run_reasons(model=None, steps=None, files=PRACTICE):
    """Why did the payment come back?. The list of words for a death counts too, as in the tool."""
    steps, rows = steps or Steps(), files.rows("reading", "Reasons")
    steps.items({row["ID"]: {"part": "Reasons", "expected": row["Right kind"], "seconds": None, "missed_death": row["Right kind"] == DIED} for row in rows})

    def one(row):
        answer = _asked(lambda: reader.why_back(row["Text from the bank"]))
        kind, seconds = answer or ("No answer", None)
        listed = looks_like_a_death(row["Text from the bank"])
        noticed = f". A death is noticed by {' and '.join(who for who, yes in (('the AI', kind == DIED), ('the word list', listed)) if yes) or 'nobody'}" if row["Right kind"] == DIED else ""
        return marked(row["ID"], "Reasons", row["Right kind"], kind, f"{row['Text from the bank']} ({seconds} s){noticed}") | {"seconds": seconds, "missed_death": row["Right kind"] == DIED and kind != DIED and not listed}
    with fresh_tools() as fresh:
        reader = _reader(fresh(), model)
        for row in rows:
            steps.do(row["ID"], lambda: one(row))
    return steps.results


def run_explanations(model=None, steps=None, files=PRACTICE):
    """Each open difference of the mornings is explained once. Practice: all 10. The one that is left from 2026 is not one of them. Another set: the ones that the answer file names,
    and one that the tool did not find counts as wrong. Code checks the numbers and names. A person reads the text and says if it is right."""
    steps, seen, expected, right = steps or Steps(), set(), files.differences(), "Every number and name is in the facts"
    steps.items({one["ID"]: {"part": "Explanations", "expected": right, "seconds": None, "facts": []} for one in expected or []})

    def explain(tool, row, item):
        facts = tool.explainer.about_difference(row)
        answer = _asked(lambda: tool.explainer.ask(DIFFERENCE, facts))
        return marked(item, "Explanations", right, right if answer else "Not shown", f"Kind {row['kind']}, {row['payment'] or row['line']}. {answer[0] if answer else 'Only the facts are shown'}") | {"seconds": answer and answer[1], "facts": facts}

    def one_of_the_file(tool, there, one):
        row = next((row for row in there if _is_about(one, row)), None)
        return explain(tool, row, one["ID"]) if row else marked(one["ID"], "Explanations", right, "The tool did not find this difference", f"Kind {one['Kind']}, {one['About']}") | {"seconds": None, "facts": []}

    def after_the_matching(tool):
        _reader(tool, model)
        there = _open_differences(tool)
        for one in expected or []:
            steps.do(one["ID"], lambda: one_of_the_file(tool, there, one))
        for row in there if expected is None else []:
            about = (row["kind"], row["payment"] or row["line"])
            if about not in seen:
                seen.add(about)
                item = f"E{len(steps.results) + 1:02}"
                steps.do(item, lambda: explain(tool, row, item))
    run_mornings(after_the_matching, files)
    return steps.results


def run_texts(model=None, steps=None, rows=None, files=PRACTICE):
    """The note above the list, the sentence about an unusual payment, and the draft of a question. The AI gets only the facts, and is asked as in the tool.
    Code checks the numbers, names and words. A person reads the text, beside what a right one says. rows are the building project's own examples, in the same form."""
    steps, rows, right = steps or Steps(), rows or files.rows("texts", "Texts"), "Every number, name and needed word fits"
    steps.items({row["ID"]: {"part": "Texts", "expected": right, "seconds": None, "facts": [], "right_text": row["A right text says"]} for row in rows})

    def one(row):
        what, to = {"Note": NOTE, "Unusual": UNUSUAL, "Question": DRAFT}[row["Part"]], row["To"]
        facts = [tuple(line.split(": ", 1)) for line in row["Facts"].splitlines()]
        try:
            text, seconds = tool.explainer.ask(what, facts, (row["Words that must be there"] or "").splitlines(), **(question_to(to, facts) if to else {}))
        except NoUsableAnswer as why:
            text, seconds, refused = None, None, f"Only the facts are shown. Code refused the last try: {why}"
        found = marked(row["ID"], "Texts", right, right if text else "Not shown", f"{row['Part']}{f' to {to}' if to else ''}. {text or refused}")
        return found | {"seconds": seconds, "facts": facts, "right_text": row["A right text says"]}
    with fresh_tools() as fresh:
        tool = fresh()
        _reader(tool, model)
        for row in rows:
            steps.do(row["ID"], lambda: one(row))
    return steps.results


def _reader(tool, model):
    if model:
        tool.reader.model = model
    return tool.reader


def _asked(question):
    try:
        return question()
    except NoUsableAnswer:
        return None
