"""Matching: one morning, every bank line and its result, open differences first. And the page of one difference, our side beside the bank's side."""
from html import escape

from fastapi import Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app import differences as d
from app import own
from app import payments as p
from app.core import CoreAdminAway
from app.dates import in_words
from app.lists import CannotRelease
from app.model import ModelStopped
from app.pages import button, day, facts, message, money, pounds, table
from app.payment_pages import link, who
from app.payment_parts import again_button, failed_words
from app.payment_words import state_words
from app.texts import say
from app.web import NotFound

OLD_YEAR = "2026"


def sees_matching(desk):
    return "V" in desk.may.groups and not desk.may.one_at_a_time


def account_words(desk, line):
    """The last 4 digits. The Head of Compliance sees none."""
    return f"{line['sort_code']}, ending {line['account_number'][-4:]}" if desk.may.last_4 else ""


def difference_link(number):
    return f'<a class="nowrap" href="/differences/{number}">{number}</a>'


def effect_words(row):
    """What it means for the bank account, in plain words."""
    if row["closed"]:
        return "Closed"
    if not row["effect"]:
        return "No gap"
    return f"{money(abs(row['effect']))} too {'little' if row['effect'] < 0 else 'much'}"


def add(app, web):
    web.tabs.append(("/matching", "Matching", sees_matching))

    def allowed(desk):
        if not sees_matching(desk):
            raise NotFound(desk)

    @app.get("/matching", response_class=HTMLResponse)
    def matching(of: str = "", desk=web.reader()):
        allowed(desk)
        return web.page(desk, "Matching with the bank", matching_page(desk, of), "/matching")

    def show(desk, number, problem="", status=200):
        found = desk.tool.differences.get(number)
        if not found:
            raise NotFound(desk)
        return HTMLResponse(web.page(desk, f"Difference {number}: {d.WORDS[found['kind']]}", message(problem) + difference_page(desk, found), "/matching"), status_code=status)

    @app.get("/differences/{number}", response_class=HTMLResponse)
    def difference(number: str, desk=web.reader()):
        allowed(desk)
        return show(desk, number)

    @app.post("/differences/{number}", response_class=HTMLResponse)
    def decide(number: str, choice: str = Form(""), desk=web.reader()):
        allowed(desk)
        if desk.job not in (own.PM, own.HF):
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                desk.tool.differences.decide(number, choice, desk.name, desk.job, desk.now)
        except (own.NotAllowed, CannotRelease, CoreAdminAway) as problem:
            return show(desk, number, f"{problem}" or say("core_away", desk.now))
        return RedirectResponse(f"/differences/{number}", status_code=303)

    def may_draft(desk, number):
        found = desk.tool.differences.get(number)
        if not sees_matching(desk) or not found or not desk.tool.explainer.can_draft(found, desk.job):
            raise NotFound(desk)
        return found

    @app.post("/differences/{number}/draft", response_class=HTMLResponse)
    def draft(number: str, desk=web.reader()):
        try:
            text = desk.tool.explainer.draft(may_draft(desk, number))
        except ModelStopped:
            return show(desk, number, say("ai_not_running", desk.now))
        return RedirectResponse(f"/differences/{number}", status_code=303) if text else show(desk, number, say("no_draft", desk.now))

    @app.post("/differences/{number}/question-sent", response_class=HTMLResponse)
    def question_sent(number: str, desk=web.reader()):
        desk.tool.explainer.sent(may_draft(desk, number), desk.name, desk.now)
        return RedirectResponse(f"/differences/{number}", status_code=303)


def matching_page(desk, of):
    tool = desk.tool
    days = [row["day"] for row in tool.database.rows("SELECT day FROM mornings ORDER BY day DESC")]
    chosen = of if of in (*days, OLD_YEAR) else days[0] if days else OLD_YEAR
    html = "".join(message(row["why"]) for row in tool.matching.refused())
    html += "".join(message(say("file_missing", desk.now, day=in_words(one))) for one in tool.matching.missing_files(desk.today))
    html += "<h2>Open differences</h2>\n" + differences_table(tool.differences.open_ones())
    links = " ".join(f'<a href="/matching?of={one}"{" aria-current=page" if one == chosen else ""}>{day(one) if one != OLD_YEAR else "The lines of 2026"}</a>' for one in (*days, OLD_YEAR))
    html += f'<nav class="days" aria-label="Days">{links}</nav>\n'
    if chosen == OLD_YEAR:
        rows = tool.matching.lines("day < '2027-01-01'")
        return html + "<h2>The bank lines of 2026, compared with our old records</h2>\n" + lines_table(desk, sorted(rows, key=lambda row: row["step"] != "Difference"))
    html += f"<h2>{day(chosen)}: should be there, and is there</h2>\n" + f'<div class="two">\n{"".join(balance_table(tool, chosen, account) for account in (p.CLIENTS_MONEY, p.FERNHAVEN))}</div>\n'
    rows = tool.matching.lines("day = ?", [chosen])
    done = sum(row["step"] != "Difference" for row in rows)
    return html + f"<h2>Every bank line of {day(chosen)}</h2>\n<p>{len(rows)} lines. {done} found their place without a person.</p>\n" + lines_table(desk, sorted(rows, key=lambda row: (row["step"] != "Difference", row["account"] != p.CLIENTS_MONEY, row["line"])))


def differences_table(rows):
    if not rows:
        return "<p>None.</p>\n"
    rows = sorted(rows, key=lambda row: (row["kind"] not in d.STOPS, row["number"]))  # the urgent ones first
    return table(["Number", "What", "About", "The bank holds", "Who", "Until"],
                 [[difference_link(row["number"]), ("<strong>Urgent.</strong> " if row["kind"] in d.STOPS else "") + escape(d.WORDS[row["kind"]]), escape(row["payment"] or row["line"] or row["account"]),
                   effect_words(row), row["owner"], day(row["due"])] for row in rows], "Open differences")


def lines_table(desk, rows):
    heads = ["Bank line", "Day", "In", "Out", "Other side"] + (["Account"] if desk.may.last_4 else []) + ["Reference", "Text", "Result", "More"]
    lines = []
    for row in rows:
        amount = money(row["pence"])
        account = [account_words(desk, row)] if desk.may.last_4 else []
        lines.append([f'<span class="nowrap">{row["line"]}</span>', f'<span class="nowrap">{day(row["day"])}</span>', amount if row["way"] == "In" else "", amount if row["way"] == "Out" else "", escape(row["name"]), *account,
                      escape(row["reference"]), escape(row["text"]), ("<strong>" if row["step"] == "Difference" else "") + escape(row["result"] or "Not matched yet") + ("</strong>" if row["step"] == "Difference" else ""),
                      difference_link(row["difference"]) if row["difference"] else ""])
    return table(heads, lines, "Bank lines", numbers={2, 3})


def balance_table(tool, chosen, account):
    found = tool.balance.of(chosen, account)
    if not found:
        return ""
    rows = [[escape(name), money(amount)] for name, amount in found["parts"].items()]
    rows += [["<strong>Should be there</strong>", f"<strong>{money(found['should'])}</strong>"], ["<strong>Is there</strong>", f"<strong>{money(found['there'])}</strong>"], ["<strong>Gap</strong>", f"<strong>{money(found['gap'])}</strong>"]]
    html = f"<section><h2>{escape(account)}</h2>\n" + table(["What", "Pounds"], rows, numbers={1})
    if found["explained"]:
        html += "<h3>What explains the gap</h3>\n" + table(["Difference", "What", "Pounds"], [[difference_link(number), escape(d.WORDS[kind]), money(effect)] for number, kind, effect in found["explained"]], numbers={2})
    return f'{html}</section>'


# One difference

def difference_page(desk, row):
    tool = desk.tool
    payment, line = row["payment"] and tool.payments.get(row["payment"]), row["line"] and tool.matching.line(row["line"])
    if payment:
        ours = [("Payment", link(payment)), ("To", who(payment)), ("Pounds", money(payment["amount"])), ("State", escape(state_words(payment)))]
        ours += [("Account", f"{payment['sort_code']}, ending {payment['account_number'][-4:]}")] if desk.may.last_4 and payment["account_number"] else []
    elif row["kind"] == d.FUNDS:
        ours = [("Expected from the fund managers", money(row["facts"]["expected"])), ("Day", day(row["day"]))]
    else:
        ours = [("We have", "no payment and no client that fits")] if row["kind"] != d.UNEXPLAINED else [("Not explained", money(row["effect"]))]
    if line:
        bank = [("Bank line", line["line"]), ("Day", day(line["day"])), (f"Pounds, {line['way'].lower()}", money(line["pence"])), ("Other side", escape(line["name"])), ("Reference", escape(line["reference"]))]
        bank += [("Account", account_words(desk, line))] if desk.may.last_4 else []
        bank += [("Text from the bank", escape(line["text"]))] if line["text"] else []
    else:
        bank = [("The bank shows", "no line")]
    text = tool.explainer.of(row["number"], tool.explainer.about_difference(row))
    explained = f'<p class="said">{escape(text)}</p>\n<p class="note">{escape(say("written_by_the_ai", desk.now))}</p>\n' if text else ""
    html = explained + f'<div class="two"><section><h2>Our record</h2>{facts(ours)}</section><section><h2>The bank</h2>{facts(bank)}</section></div>\n'
    state = f"Closed on {day(row['closed'])} by {row['closed_by'].replace('The tool', 'the tool')}: {row['how']}" if row["closed"] else (row["how"] or "Open") + f". {row['owner']}, until {day(row['due'])}"
    html += facts([("State", escape(state)), ("In the bank account", effect_words(row)), ("Open since", day(row["opened"])), ("What the tool did", escape(what_the_tool_did(tool, row)))])
    if row["closed"]:
        return html
    html += draft_part(desk, row)
    if d.is_money_in(row):
        return html + ('<p><a href="/money-in">Decide it on the page Money in</a></p>\n' if desk.job in (own.PM, own.HF) else "")
    if payment and tool.own.can_prepare_again(payment):
        return html + f"<p>{escape(failed_words(desk, payment))}</p>\n" + again_button(desk, payment)
    choices = tool.differences.choices(row, desk.job, desk.today)
    if not choices:
        return html + f"<p>{escape(say(NEXT[row['kind']], row['opened']))}</p>\n"
    return html + "<h2>What can be done</h2>\n" + "".join(f'<form method="post" action="/differences/{row["number"]}"><p>{escape(words)}</p><button name="choice" value="{escape(choice)}">{escape(choice)}</button></form>\n' for choice, words in choices.items())


def draft_part(desk, row):
    """A question that the AI drafts, and that a person copies and sends."""
    explainer, number = desk.tool.explainer, row["number"]
    if not explainer.can_draft(row, desk.job):
        return ""
    draft = explainer.draft_of(number)
    html = "<h2>A question</h2>\n"
    if draft:
        money_in = row["kind"] in d.MONEY_IN
        html += f'<blockquote>{escape(draft)}</blockquote>\n<p class="note">{escape(say("draft_for_service" if money_in else "draft_to_copy", desk.now))}</p>\n'
        if not money_in and not row["facts"].get("question_sent"):
            html += button(f"/differences/{number}/question-sent", "I have sent this question")
    return html + button(f"/differences/{number}/draft", "Draft it again" if draft else "Draft a question", True)


NEXT = {kind: f"next_{kind}" for kind in d.WORDS if kind not in d.MONEY_IN}  # the names of the texts


def what_the_tool_did(tool, row):
    did = {d.NOT_THERE_YET: "It looks again each morning"}.get(row["kind"], "It counted it in the balance of the day")
    if row["kind"] == d.CAME_BACK and row["payment"][0] == "P":  # nobody has to be told about our own payment
        did = "It told core admin that the money is back"
    if row["kind"] in d.STOPS:
        did = "It stopped all sending"
    if row["effect"] < 0 and row["account"] == p.CLIENTS_MONEY and row["kind"] != d.NOT_THERE_YET:
        did += f", and counted {pounds(-row['effect'])} for Fernhaven's top-up"
    return did + "."
