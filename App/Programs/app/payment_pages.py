"""The list of payments, and the page of one payment. What a person sees goes by the person's job."""
from html import escape

from fastapi import Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app import own
from app import payments as p
from app.checks import DO_NOT_SEND, HOW, SEND
from app.exchange import FileRefused
from app.pages import button, day, facts, message, moment, money, panel, pounds, table, way
from app.payment_parts import bank_part, own_part, return_part
from app.payment_words import progress, state_words
from app.texts import say
from app.web import NotFound

NEEDS_FIRST = [p.NEEDS, p.NEEDS_APPROVAL, p.BACK, p.NO_ANSWER, p.IN_LIST, p.READY, p.WAITS, p.ON_HOLD, p.REFUSED, p.CAME_BACK, p.SENT, p.CANCELLED]


def shown_state(desk, payment, words=state_words):
    return say("on_hold", desk.now) if payment["state"] == p.ON_HOLD else words(payment)


def approvals(payment):
    return "; ".join(f"{a['by']}, {a['role']}, {moment(a['at'])}" for a in payment["approvals"]) or "None yet"


def sees_all_of(desk, payment):
    """Group U. Complaint handlers have it for compensation only."""
    return "U" in desk.may.groups and (not desk.may.only_compensation or payment["source"] == "Complaints agent")


def visible(desk, words=""):
    """The payments that this person may see, and that fit the words. Fernhaven's own payments are in group U only."""
    words = words.strip().casefold()
    rows = [row for row in desk.tool.payments.all() if row["client_id"] or sees_all_of(desk, row)]
    return [row for row in rows if any(words in (text or "").casefold() for text in (row["number"], row["client_id"], row["client"], row["name"], row["kind"]))]


def find_form(words=""):
    """For who has nothing else to do on Home. All others use the search of the header."""
    return f"""<form method="get" action="/payments" class="bar"><label>Find a payment
<input name="find" size="40" value="{escape(words)}"></label><button>Find</button></form>
<p class="note">Type a client's name, a client number or a payment number.</p>
"""


def show_all(words):
    return f'<p>Found for "{escape(words)}". <a href="/payments">Show all payments</a></p>\n'


def add(app, web):
    web.tabs.append(("/payments", "Payments", lambda desk: "D" in desk.may.groups))

    @app.get("/payments", response_class=HTMLResponse)
    def payments(find: str = "", desk=web.reader()):
        words, rows = find.strip(), []
        if words or not desk.may.one_at_a_time:
            rows = visible(desk, words)
        if desk.may.one_at_a_time and (not words or len({row["client_id"] for row in rows}) > 1):
            return web.page(desk, "Payments", find_form(words) + f"<p>{say("one_client_at_a_time", desk.now)}</p>\n", "/payments", words=words)
        rows.sort(key=lambda row: (NEEDS_FIRST.index(row["state"]), row["number"]))
        return web.page(desk, "Payments", (show_all(words) if words else "") + (payments_table(desk, rows) if rows else f"<p>{escape(say('nothing_found', desk.now)) if words else 'No payment has arrived yet.'}</p>\n"), "/payments", words=words)

    @app.get("/payments/{number}", response_class=HTMLResponse)
    def payment(number: str, desk=web.reader()):
        return web.page(desk, *payment_page(desk, find(desk, number)), "/payments")

    @app.post("/payments/{number}/decide", response_class=HTMLResponse)
    def decide(number: str, choice: str = Form(""), how: str = Form(""), desk=web.reader()):
        payment = find(desk, number)
        if desk.job != own.PM:
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                desk.tool.checks.decide(number, choice, how, desk.name, desk.now)
                desk.tool.look_again(desk.now)
        except own.NotAllowed:
            title, body = payment_page(desk, payment)
            return web.page(desk, title, message(say("choose_how_you_know", desk.now)) + body, "/payments")
        except FileRefused:
            title, body = payment_page(desk, find(desk, number))
            return web.page(desk, title, message(say("file_refused", desk.now)) + body, "/payments")
        return RedirectResponse(f"/payments/{number}", status_code=303)

    @app.post("/payments/{number}/again", response_class=HTMLResponse)
    def again(number: str, desk=web.reader()):
        """Our own tax or charges that the bank refused, or that came back. The second of two clicks shows the payment that is there already."""
        payment = find(desk, number)
        try:
            with desk.tool.lock:
                new = desk.tool.own.prepare_again(number, desk.name, desk.job, desk.now)
        except own.NotAllowed as problem:
            title, body = payment_page(desk, payment)
            return web.page(desk, title, message(f"{problem}") + body, "/payments")
        return RedirectResponse(f"/payments/{new}", status_code=303)

    @app.post("/payments/{number}/full-account", response_class=HTMLResponse)
    def full_account(number: str, desk=web.reader()):
        """Only the Payments Manager, and each opening is recorded."""
        payment = find(desk, number)
        if not desk.may.full_numbers:
            raise NotFound(desk)
        with desk.tool.database.change() as db:
            desk.tool.record.add(db, desk.tool.now(), desk.name, "Full account number opened", number, payment["client_id"])
        return web.page(desk, *payment_page(desk, payment, full=True), "/payments")


def find(desk, number):
    payment = desk.tool.payments.get(number)
    if not payment or not (payment["client_id"] or sees_all_of(desk, payment)):
        raise NotFound(desk)
    return payment


def payments_table(desk, rows):
    if "U" not in desk.may.groups or desk.may.only_compensation:
        return table(["Payment", "Client", "Progress"], [[link(row), who(row), escape(shown_state(desk, row, progress))] for row in rows], "Payments")
    return table(["Payment", "Client", "What", "Pounds", "State", "Why", "Approved by"],
                 [[link(row), who(row), escape(row["kind"]) + (", same-day" if row["same_day"] else ""), money(row["amount"]), escape(shown_state(desk, row)),
                   escape(row["why"] or ""), escape(", ".join(a["by"] for a in row["approvals"]))] for row in rows], "Payments", numbers={3})


def link(row):
    return f'<a class="nowrap" href="/payments/{row["number"]}">{row["number"]}</a>'


def who(row):
    return f'{escape(row["client"])}, {row["client_id"]}' if row["client_id"] else escape(row["name"])


def bank_account(desk, payment, full=False):
    """The name and the last 4 digits. The full number only for the Payments Manager, after one more click."""
    if full:
        return f'{escape(payment["name"])}, {payment["sort_code"]}, {payment["account_number"]}'
    if not payment["account_number"]:
        return "We hold no bank account"
    words = f'{escape(payment["name"])}, account ending {payment["account_number"][-4:]}'
    return words + (button(f'/payments/{payment["number"]}/full-account', "Show the full number", quiet=True) if desk.may.full_numbers else "")


def payment_page(desk, payment, full=False):
    title = f'Payment {payment["number"]}, {payment["client"] or payment["name"]}'
    if not sees_all_of(desk, payment):
        rows = [("Client", who(payment)), ("Progress", escape(shown_state(desk, payment, progress)))]
        return title, facts(rows + ([("Bank account", bank_account(desk, payment))] if "Q" in desk.may.groups else []))
    rows = [("Client" if payment["client_id"] else "To", who(payment)), ("What", escape(payment["kind"]) + (", same-day" if payment["same_day"] else "")), ("For the receiver", pounds(payment["amount"]))]
    if payment["tax"] or payment["before_tax"] != payment["amount"]:
        rows += [("Before tax", pounds(payment["before_tax"])), ("Tax for HMRC with this number", pounds(payment["tax"]))]
    rows += [("State", escape(shown_state(desk, payment))), ("Why", escape(payment["why"] or "")), ("Approved by", escape(approvals(payment)))]
    rows += [("Takes the place of", f'<a href="/payments/{payment["replaces"]}">{payment["replaces"]}</a>')] if payment["replaces"] else []
    later = desk.tool.own.next_of(payment["number"])
    rows += [("Next payment", f'<a href="/payments/{later["next"]}">{later["next"]}</a>')] if later and later["next"] else []
    rows += [("Bank account", bank_account(desk, payment, full))] if "Q" in desk.may.groups else []
    top = f'<div class="top">{panel(payment["kind"], pounds(payment["amount"]), escape(shown_state(desk, payment)))}{way(steps(desk, payment))}</div>\n'
    return title, top + question(desk, payment) + facts(row for row in rows if row[1]) + own_part(desk, payment) + return_part(desk, payment) + decisions(desk, payment) + bank_part(desk, payment)


def steps(desk, payment):
    """What has happened with it, and what comes. Why it waits stands under "State"."""
    sent, state = payment["sent_on"], payment["state"]
    found = [(bool(payment["approved_at"]), say("step_approved", desk.now, when=moment(payment["approved_at"])) if payment["approved_at"] else say("step_approval", desk.now)),
             (bool(payment["list"]), say("step_listed", desk.now, list=payment["list"]) if payment["list"] else say("step_list", desk.now)),
             (bool(sent), say("step_sent", desk.now, when=day(sent)) if sent else say("step_send", desk.now))]
    if state == p.CANCELLED:
        return [step for step in found if step[0]] + [(True, say("step_cancelled", desk.now))]
    if state == p.REFUSED:
        return found + [(True, say("step_refused", desk.now))]
    accepted = state in (p.SENT, p.CAME_BACK)
    return found + [(accepted, say("step_accepted" if accepted else "step_accepts", desk.now))] + ([(True, say("step_came_back", desk.now))] if state == p.CAME_BACK else [])


def question(desk, payment):
    """An unusual payment, for the Payments Manager. Fixed choices and no free text, so nobody writes a suspicion here."""
    if desk.job != own.PM or payment["state"] != p.NEEDS:
        return ""
    open_one = desk.tool.checks.open_question(payment, desk.today)
    if not open_one:
        return ""
    ways = "".join(f'<label class="choice"><input type="radio" name="how" value="{escape(how)}"> {escape(how)}</label>' for how in HOW)
    text = desk.tool.explainer.of(payment["number"], desk.tool.explainer.about_payment(payment, open_one.why))
    said = f'<p class="said">{escape(text)}</p>\n<p class="note">{escape(say("written_by_the_ai", desk.now))}</p>\n' if text else ""
    return f"""<h2>Your decision</h2>
{said}<p>{escape(open_one.why)}</p>
<form method="post" action="/payments/{payment["number"]}/decide"><fieldset><legend>How do you know that it is right?</legend>{ways}</fieldset>
<div class="row"><button name="choice" value="{SEND}">{SEND}</button><button class="quiet" name="choice" value="{DO_NOT_SEND}">{DO_NOT_SEND}</button></div></form>
<p class="note">"{SEND}" says only that the unusual thing is explained. It is not an approval.</p>
"""


def decisions(desk, payment):
    rows = desk.tool.checks.decisions(payment["number"])
    return "<h2>Decided</h2>\n" + table(["When", "Who", "Decision", "How this is known", "What was unusual"], [[moment(row["at"]), escape(row["by"]), escape(row["choice"]), escape(row["how"]), escape(row["why"])]
                                                                                                           for row in rows]) if rows else ""
