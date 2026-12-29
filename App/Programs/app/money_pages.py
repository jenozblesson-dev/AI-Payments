"""Money in, one line at a time. And our own payments with their sums, the tax months, the claims and the fixed payees."""
from html import escape

from fastapi import Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app import own, sums
from app import payments as p
from app.candidates import candidates, is_an_order
from app.core import CoreAdminAway
from app.dates import in_words
from app.duties import CLAIM_PREPARED
from app.exchange import FileRefused
from app.lists import CannotRelease
from app.moneyin import BOOK_IT, NOT_OURS
from app.pages import button, day, facts, message, money, pounds, table
from app.payees import NotAChange
from app.payment_pages import link, payment_page
from app.payment_parts import hmrc_words
from app.payment_words import state_words
from app.texts import say
from app.web import NotFound

PAYEES = {"clients": "Our account for clients' money", "fernhaven": "Our payments account", "hmrc": "Tax", "fund managers": "Units sold and bought"}


def sees_money(desk):
    return desk.job in (own.PM, own.HF)


def add(app, web):
    web.tabs += [("/money-in", "Money in", sees_money), ("/own-payments", "Our own payments", sees_money)]

    def allowed(desk):
        if not sees_money(desk):
            raise NotFound(desk)

    def show_money(desk, problem=""):
        return web.page(desk, "Money in", message(problem) + money_page(desk), "/money-in")

    @app.get("/money-in", response_class=HTMLResponse)
    def money_in(desk=web.reader()):
        allowed(desk)
        return show_money(desk)

    @app.post("/money-in/{line}", response_class=HTMLResponse)
    def decide(line: str, choice: str = Form(""), client: str = Form(""), desk=web.reader()):
        allowed(desk)
        try:
            with desk.tool.lock:
                desk.tool.money_in.decide(line, choice, client, desk.name, desk.job, desk.now)
        except (own.NotAllowed, CoreAdminAway) as problem:
            return show_money(desk, f"{problem}" or say("core_away", desk.now))
        return RedirectResponse("/money-in", status_code=303)

    def show_own(desk, problem=""):
        return web.page(desk, "Our own payments", message(problem) + own_page(desk), "/own-payments")

    @app.get("/own-payments", response_class=HTMLResponse)
    def own_payments(desk=web.reader()):
        allowed(desk)
        return show_own(desk)

    @app.post("/own-payments/claims/{number}", response_class=HTMLResponse)
    def claim(number: str, desk=web.reader()):
        return change(desk, lambda: desk.tool.duties.approve_claim(number, desk.name, desk.job, desk.now))

    @app.post("/own-payments/payees/{what}", response_class=HTMLResponse)
    def payee(what: str, step: str = Form(""), sort_code: str = Form(""), account_number: str = Form(""), desk=web.reader()):
        payees = desk.tool.payees
        steps = {"enter": lambda: payees.ask_change(what, sort_code.strip().upper(), account_number.strip(), desk.name, desk.job, desk.now), "agree": lambda: payees.agree(what, desk.name, desk.job, desk.now),
                 "give up": lambda: payees.give_up(what, desk.name, desk.now)}
        if step not in steps:
            raise NotFound(desk)
        return change(desk, steps[step])

    def change(desk, step):
        allowed(desk)
        try:
            with desk.tool.lock:
                step()
        except (own.NotAllowed, NotAChange) as problem:
            return show_own(desk, f"{problem}")
        except FileRefused:
            return show_own(desk, say("file_refused", desk.now))
        return RedirectResponse("/own-payments", status_code=303)

    def on_the_page_of_the_payment(desk, number, step):
        allowed(desk)
        payment = desk.tool.payments.get(number)
        if not payment:
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                step()
                desk.tool.run()
        except (own.NotAllowed, CannotRelease) as problem:
            title, body = payment_page(desk, payment)
            return web.page(desk, title, message(f"{problem}") + body, "/payments")
        except FileRefused:
            title, body = payment_page(desk, desk.tool.payments.get(number))
            return web.page(desk, title, message(say("file_refused", desk.now)) + body, "/payments")
        except own.NotThisPerson:
            raise NotFound(desk) from None
        return RedirectResponse(f"/payments/{number}", status_code=303)

    @app.post("/payments/{number}/approve", response_class=HTMLResponse)
    def approve(number: str, desk=web.reader()):
        return on_the_page_of_the_payment(desk, number, lambda: desk.tool.own.approve(number, desk.name, desk.job, desk.now))

    @app.post("/payments/{number}/release-top-up", response_class=HTMLResponse)
    def release_top_up(number: str, desk=web.reader()):
        return on_the_page_of_the_payment(desk, number, lambda: desk.tool.lists.release_top_up(number, desk.name, desk.job, desk.now))

    @app.post("/payments/{number}/reason", response_class=HTMLResponse)
    def reason(number: str, kind: str = Form(""), desk=web.reader()):
        return on_the_page_of_the_payment(desk, number, lambda: desk.tool.returns.choose(number, kind, desk.name, desk.job, desk.now))


# Money in

def money_page(desk):
    rows = desk.tool.money_in.open_lines()
    if not rows:
        return f"<p>{say('no_money_waits', desk.now)}</p>\n"
    html = f"<p>{len(rows)} amount{'' if len(rows) == 1 else 's'}, {pounds(sum(line['pence'] for _, line in rows))}. {say('money_is_counted', desk.now)}</p>\n"
    desk.tool.reader.opened([line["first"] for _, line in rows], desk.job)
    return html + "".join(one_line(desk, difference, line) for difference, line in rows)


def one_line(desk, difference, line):
    tool = desk.tool
    everybody = candidates(line, tool.core, most=None)
    reading = tool.reader.of(line["first"])
    suggested = reading and reading["answer"]
    filled_in = tool.money_in.to_fill_in(line, everybody, suggested)
    checks = " ".join(why for _, why in difference["facts"].get("checks", [])) or say("no_client_number", desk.now)
    asked = difference["facts"].get("asked")
    choices = tool.money_in.choices(line, difference)
    if difference["facts"].get("waits_for"):
        checks += f" {say('limit_is_there' if BOOK_IT in choices else 'waits_for_the_limit', desk.now)}"
    rows = [("From", f"{escape(line['name'])}, {line['sort_code']}, account ending {line['account_number'][-4:]}"), ("Reference", escape(line["reference"])), ("Why it was not booked", escape(checks)), ("The AI suggests", escape(suggestion(desk, suggested, filled_in)))]
    rows += [("Because of", f'"{escape(reading["words"])}"')] if suggested and reading["words"] else []
    rows += [("Everybody who could have sent it", who_could_have_sent_it(desk, everybody))]
    if reading and reading["clue"]:
        note = reading["clue"]
        rows += [("A note in the CRM", f"{day(note['date'])}, {escape(tool.core.client(note['client_id'])['name'])}, {note['client_id']}: \"{escape(note['text'])}\"")]
    rows += [("Please look", escape(say("order_to_the_ai", desk.now)))] if is_an_order(line) else []
    back = tool.money_in.sent_back_payment(line)
    returned = tool.payments.get(difference["facts"].get("sent_back") or "")
    rows += [("Came back", escape(say("back_came_back", desk.now, payment=returned["number"], day=day(returned["came_back_on"]), reason=returned["reason"] or "no reason")))] if returned else []
    rows += [("Refused", escape(say("back_was_refused", desk.now, payment=back["number"], reason=back["reason"] or "no reason")))] if back and back["state"] == p.REFUSED else []
    rows += [("Asked", f"Customer Services asks {escape(asked)}")] if asked else []
    html = f'<section class="item"><h2>{pounds(line["pence"])}, arrived on {day(line["day"])}</h2>\n{facts(rows)}<p class="message">{escape(say("unknown_sender", desk.now))}</p>\n'
    if desk.job != own.PM:
        return html + "<p>The Payments Manager decides.</p></section>\n"
    booking = tool.money_in.booking(line)
    if booking:
        return html + f"<p>{escape(say('booking_waits', desk.now, client=booking['client_id']))}</p></section>\n"
    if not choices:
        return html + f"<p>{escape(say('being_sent_back', desk.now, payment=back['number']))}</p></section>\n"
    html += f"""<form method="post" action="/money-in/{line["line"]}"><label>Client number<input name="client" size="10" value="{filled_in}"></label>
<div class="row">{"".join(f'<button{"" if choice == BOOK_IT else ' class="quiet"'} name="choice" value="{choice}">{choice}</button>' for choice in choices)}</div></form>
"""
    return html + (f"<p>{link(back)} is prepared to send it back. {escape(state_words(back))}.</p>" if tool.money_in.waits_to_go_back(line) else f'<p class="note">{escape(say("not_ours_means", desk.now))}</p>') + "</section>\n"


def suggestion(desk, suggested, filled_in):
    if suggested is None:
        return say("no_suggestion", desk.now)
    if not suggested:
        return say("nobody_suggested", desk.now)
    names = " or ".join(f"{desk.tool.core.client(client)['name']}, {client}" for client in suggested)
    return f"{names}. {say('one_client_fits' if filled_in else 'two_clients_fit' if len(suggested) > 1 else 'not_certain', desk.now)}"


def who_could_have_sent_it(desk, everybody):
    """What code found before the AI was asked, with what speaks for each client."""
    if not everybody:
        return escape(say("no_client_fits", desk.now))
    return '<ul class="dots">' + "".join(f"<li>{escape(row['name'])}, {row['client_id']}: {escape(' '.join(row['found']))}</li>" for row in everybody) + "</ul>"


# Our own payments

def own_page(desk):
    tool = desk.tool
    rows = tool.payments.all("source != 'Core admin'")
    waiting = [row for row in rows if row["state"] == p.NEEDS_APPROVAL]
    html = "<h2>Waiting for an approval</h2>\n" + (own_table(tool, waiting) if waiting else "<p>None.</p>\n")
    rest = [row for row in reversed(rows) if row not in waiting]
    html += "<h2>All others</h2>\n" + (own_table(tool, rest) if rest else "<p>None yet.</p>\n")
    return html + tax_part(desk) + relief_part(desk) + payees_part(desk) + phone_list(desk)


def phone_list(desk):
    found = desk.tool.library.new_phone_list()
    return f"<p>{say('check_extension', desk.now, document=found[0], version=found[1])}</p>\n" if found else ""


def own_table(tool, rows):
    waits = any(row["state"] == p.NEEDS_APPROVAL for row in rows)
    return table(["Payment", "What", "To", "Pounds", "State"] + ["Still needed"] * waits, [[link(row), escape(row["kind"]), escape(row["client"] or row["name"]), money(row["amount"]), escape(state_words(row))]
                                                                                           + ([escape(" and ".join(own.still_needed(row)))] if waits else []) for row in rows], "Our own payments", numbers={3})


def tax_part(desk):
    """The tax month that is running, and the ones before it."""
    _, last = sums.tax_month(desk.today)
    rows = desk.tool.duties.tax_lines(last)
    return (f"<h2>Tax for HMRC</h2>\n<p>The tax month that ends on {in_words(last)}: {pounds(sum(row['tax'] for row in rows))} until now. {hmrc_words(desk, sums.tax_due(last, desk.tool.days))}</p>\n"
            + (table(["Payment", "Client", "Sent on", "Tax"], [[link(row), escape(row["client"]), day(row["sent_on"]), money(row["tax"])] for row in rows], numbers={3}) if rows else ""))


def relief_part(desk):
    duties = desk.tool.duties
    waiting = duties.expected(desk.today)
    html = f"<h2>Tax relief</h2>\n<p>Not claimed yet: {pounds(sum(row['relief'] for row in waiting))} for {len(waiting)} payment{'' if len(waiting) == 1 else 's'} into a pension. {say('smallest_claim', desk.today)}</p>\n"
    for claim in duties.claims():
        lines = table(["Client", "Arrived on", "Paid", "Relief"], [[row["client_id"], day(row["arrived"]), money(row["paid"]), money(row["relief"])] for row in duties.claim_lines(claim["number"])], numbers={2, 3})
        html += f"<h3>Claim {claim['number']} for the tax month until {day(claim['month_end'])}: {pounds(claim['total'])}. {escape(claim['state'])}</h3>\n{lines}"
        if claim["state"] == CLAIM_PREPARED and desk.job == own.PM:
            html += button(f"/own-payments/claims/{claim['number']}", f"Approve the claim of {pounds(claim['total'])}")
    return html


def payees_part(desk):
    """A change needs both people, and a call to a number that we already hold."""
    changes = {row["what"]: row for row in desk.tool.payees.changes()}
    rows = [[escape(row["name"]), PAYEES[row["what"]], f"{row['sort_code']}, ending {row['account_number'][-4:]}", escape(row["confirmed_by"])] for row in desk.tool.payees.all()]
    html = "<h2>Fixed payees</h2>\n" + table(["Name", "For", "Account", "Confirmed by"], rows, "Fixed payees")
    for what, change in changes.items():
        words = escape(say("payee_new_number", desk.now, who=change["by"], payee=desk.tool.payees.get(what)["name"], number=f"{change['sort_code']}, ending {change['account_number'][-4:]}"))
        other = button(f"/own-payments/payees/{what}", "Agree, I called them on a number that we already hold", step="agree") if desk.job != change["job"] else ""
        html += f"<p>{words}</p>\n{other}" + button(f"/own-payments/payees/{what}", "Do not use the new number", True, step="give up")
    options = "".join(f'<details class="why"><summary>New number for {escape(row["name"])}</summary><form method="post" action="/own-payments/payees/{row["what"]}" class="small"><input type="hidden" name="step" value="enter">'
                      '<label>Sort code<input name="sort_code" placeholder="ZZ-00-08" required></label><label>Account number<input name="account_number" inputmode="numeric" required></label>'
                      f"<p class=\"note\">{say('payee_call_first', desk.now)}</p><button>Enter it, and ask the other person</button></form></details>\n" for row in desk.tool.payees.all() if row["what"] not in changes)
    return html + options
