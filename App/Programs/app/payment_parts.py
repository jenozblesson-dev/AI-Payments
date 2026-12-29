"""Three parts of the page of one payment: the sum behind our own payment, why a payment came back, and its lines at the bank."""
from datetime import date
from html import escape

from app import own
from app import payments as p
from app.alone import READING
from app.dates import in_words
from app.differences import AGAIN_BY_US
from app.pages import button, day, facts, money, pounds, table
from app.returns import KINDS, NOT_SAID
from app.texts import say


def hmrc_words(desk, due, sent_on=None):
    if not due:
        return say("hmrc_day_not_known", desk.now)
    return say("late_for_hmrc" if (sent_on or f"{desk.today}") > f"{due}" else "hmrc_must_have_it", desk.now, day=day(due))


def failed_words(desk, payment):
    """The bank refused our tax or our charges, or they came back. For tax with the day on which HMRC must have it."""
    text = say("own_refused" if payment["state"] == p.REFUSED else "own_came_back", desk.now, payment=payment["number"], kind=payment["kind"], amount=pounds(payment["amount"]), reason=payment["reason"] or "no reason")
    return text + (f" {hmrc_words(desk, desk.tool.own.sum_of(payment['number'])['due'])}" if payment["kind"] == own.TAX else "")


def again_button(desk, payment):
    return button(f"/payments/{payment['number']}/again", AGAIN_BY_US) if desk.job == own.PM else ""


def own_part(desk, payment):
    """The sum behind the amount, line by line, and the approval."""
    if payment["source"] != "Own":
        return ""
    found, html = desk.tool.own.sum_of(payment["number"]), ""
    if found and found["steps"]:
        html += "<h2>The sum</h2>\n" + table(["What", "Pounds"], [[escape(what), money(amount)] for what, amount in found["steps"]] + [["<strong>Together</strong>", f"<strong>{money(payment['amount'])}</strong>"]], numbers={1})
    if desk.tool.own.can_prepare_again(payment):
        html += f'<p class="message">{escape(failed_words(desk, payment))}</p>\n' + again_button(desk, payment)
    elif found and payment["kind"] == own.TAX and not desk.tool.own.next_of(payment["number"]):
        html += f"<p>{hmrc_words(desk, found['due'], payment['sent_on'])}</p>\n"
    if payment["kind"] == own.SENT_BACK:
        html += f'<p class="message">{escape(say("unknown_sender", desk.now))}</p>\n'
    if payment["state"] == p.NEEDS_APPROVAL and desk.job in (own.PM, own.HF):
        needed = own.still_needed(payment)
        if desk.job in needed or (desk.job == own.HF and needed == [own.PM]):
            html += button(f"/payments/{payment['number']}/approve", f"Approve {pounds(payment['amount'])}")
        else:
            html += f"<p>It waits for the {escape(' and the '.join(needed))}.</p>\n"
    if payment["kind"] == own.TOP_UP and payment["state"] in (p.READY, p.IN_LIST) and desk.job == own.HF and desk.tool.stops.now():
        html += f"<p>{say('only_a_top_up', desk.now)}</p>\n" + button(f"/payments/{payment['number']}/release-top-up", f"Send {pounds(payment['amount'])} to the clients' account now")
    return html


def return_part(desk, payment):
    """Why it came back. Without the AI, a person chooses the kind. The bank's words belong to its lines (group V), so a complaint handler reads only "Came back"."""
    if payment["state"] != p.CAME_BACK or not payment["return_kind"] or "V" not in desk.may.groups:
        return ""
    html = "<h2>Why it came back</h2>\n" + facts([("Text from the bank", escape(payment["reason"] or "None")), ("Kind", escape(payment["return_kind"]))])
    if payment["return_kind"] != NOT_SAID or desk.job != own.PM or payment["source"] == "Own":
        return html
    reading = desk.tool.reader.of(payment["number"])
    suggested = reading and reading["answer"] if desk.tool.alone.is_on(READING) else None
    if suggested:
        desk.tool.reader.opened([payment["number"]], desk.job)
        html += f"<p>{escape(say('reason_suggested', desk.now, kind=suggested))}</p>\n"
    options = f'<option value="">{say("no_choice_yet", desk.now)}</option>' + "".join(f"<option{' selected' if kind == suggested else ''}>{kind}</option>" for kind in KINDS[:-1])
    return html + f'<form method="post" action="/payments/{payment["number"]}/reason" class="small"><label>Choose the reason<select name="kind">{options}</select></label><button>Save the reason</button></form>\n'


def bank_part(desk, payment):
    """What the bank's files show for this payment. Bank lines are group V."""
    if "V" not in desk.may.groups:
        return ""
    rows = desk.tool.matching.lines("payment = ?", [payment["number"]])
    return "<h2>At the bank</h2>\n" + table(["Bank line", "Day", "In or out", "Pounds", "Result"], [[row["line"], day(row["day"]), row["way"], money(row["pence"]), escape(row["result"] or "")] for row in rows], numbers={3}) if rows else ""
