"""Home: what this person has to do now. Fixed rules make the list, urgent things first."""
import re
from collections import Counter
from html import escape

from app import alone_pages, lists
from app import payments as p
from app.core import CoreAdminAway
from app.dates import at
from app.differences import is_money_in
from app.list_pages import answers, count_words
from app.own import HF, PM, TAX, still_needed
from app.pages import day, message, moment, money, panel, pounds
from app.payment_parts import again_button, failed_words
from app.texts import say
from app.working_days import ANSWERS

HEAD_OF_COMPLIANCE = "Head of Compliance"
WHO = (PM, HF, HEAD_OF_COMPLIANCE)
FIRST_SENTENCE = re.compile(r"[^.]*(?:\.\d[^.]*)*(?<=\w\w)\. ")  # a point inside an amount or after one letter is not its end


def part(desk):
    """The first thing in the green panel, today's list and the sending beside it, and the other things below."""
    if desk.job not in WHO:
        return ""
    first, *others = things(desk) or [None]
    main = thing(first, as_panel=True) if first else "<section><h2>Needs you</h2>\n<p>Nothing at the moment.</p></section>\n"
    beside = todays_list(desk) + alone_pages.sending(desk)
    top = f'<div class="top">{main}<div>{beside}</div></div>\n' if beside else main
    rest = f'<h2>Next</h2>\n<ul class="rows">{"".join(thing(one) for one in others)}</ul>\n' if others else ""
    return messages(desk) + working_day(desk) + top + rest + balances(desk)


def thing(one, as_panel=False):
    """One thing to do: what it is, the rest of its words, and the button that opens it."""
    text, address, *more = one
    what, _, rest = text.partition(". ") if FIRST_SENTENCE.match(text) else (text, "", "")
    what = what.removesuffix(".")
    button = "Decide" if text.startswith("Decide") else "Open the list" if address == "/lists" else "Open"
    if as_panel:
        return panel("Needs you", what, escape(rest), (f'<a class="button" href="{address}">{button}</a>' if address else "") + "".join(more))
    name = f'<a href="{address}">{escape(what)}</a>' if address else escape(what)
    opens = f'<a class="button quiet" href="{address}" aria-label="{"" if button == "Decide" else "Open: "}{escape(what)}">{button}</a>' if address else ""
    return f'<li><div><strong>{name}</strong>{f"<p>{escape(rest)}</p>" if rest else ""}{"".join(more)}</div>{opens}</li>\n'


def waiting(desk):
    """{address of a tab: how many things wait there}, for the menu."""
    if desk.job not in WHO:
        return {}
    tabs = [f"/{address.split('/')[1]}" for _, address, *_ in things(desk) if address]
    return Counter("/matching" if tab == "/differences" else tab for tab in tabs)


def todays_list(desk):
    """In one sentence, for the two people who can release it."""
    if desk.job not in (PM, HF):
        return ""
    found, tool = desk.tool.lists.of_day(desk.today), desk.tool
    rows = tool.lists.on(found["number"]) if found else tool.payments.all("state = 'Ready'")
    what = f"{count_words(rows)}, {pounds(sum(row['amount'] for row in rows))}"
    if not found and not tool.days.working_days(desk.today, desk.today):
        said = say("list_waits_for_the_day" if tool.days.question() else "no_working_day", desk.now)
    elif not found and not rows:
        said = say("home_list_nothing", desk.now)
    elif not found:
        said = say("home_list_open", desk.now, payments=what)
    elif found["state"] == lists.CLOSED:
        said = f"{what}. {say('home_list_closed', desk.now)}"
    elif found["state"] in (lists.RELEASED, lists.ANSWERED):
        said = f"{what}. {answers(desk, rows)}"
    else:
        said = say("list_empty", desk.now, when=moment(found["closed_at"])) if found["state"] == lists.EMPTY else say("not_sent_in_time", desk.now)
    return f'<h2>Today\'s list</h2>\n<p>{said} <a href="/lists">Open the list</a></p>\n'


def working_day(desk):
    """After the end of the list of bank holidays. One click answers it for the whole day."""
    if desk.job not in (PM, HF) or not desk.tool.days.question():
        return ""
    buttons = "".join(f'<button name="answer" value="{answer}">{answer}</button>' for answer in ANSWERS)
    return f'<form method="post" action="/working-day" class="message"><p>{escape(say("working_day_question", desk.now))}</p><div class="row">{buttons}</div></form>\n'


def messages(desk):
    tool, texts = desk.tool, []
    stop = tool.stops.now()
    if stop:
        texts.append(say("sending_stopped", desk.now, when=moment(stop["at"]), reasons=f"{' '.join(stop['reasons'])} "))
    try:
        if tool.core.sending_stopped():
            texts.append(say("core_stopped", desk.now))
    except CoreAdminAway:
        texts.append(say("core_away", desk.now))
    texts += [say("core_did_not_take", desk.now, why=why) for why in tool.core.not_taken()] + [row["why"] for row in tool.matching.refused()]
    found = tool.lists.of_day(desk.today)
    if found and found["state"] == lists.NOT_RELEASED:
        texts.append(say("not_sent_in_time", desk.now))
    if tool.laptop and tool.lists.too_late(desk.now):
        texts.append(say("bank_closed", desk.now))
    return "".join(message(text) for text in texts)


def balances(desk):
    """What each account holds."""
    html = ""
    for account in (p.CLIENTS_MONEY, p.FERNHAVEN):
        found = desk.tool.balance.last(account)
        if found:
            should = "and so should it be" if not found["gap"] else f"and {money(found['should'])} should be there. The gap is {money(found['gap'])}"
            html += (f'<section><p><a href="/matching">{escape(account)}</a></p>\n<p class="much">{pounds(found["there"])}</p>\n'
                     f'<p class="note">in the bank at the end of {day(found["day"])}, {should}. Checked on {moment(found["checked_at"])}.</p></section>\n')
    return "<h2>The bank accounts</h2>\n" + (f'<div class="two">{html}</div>\n' if html else f"<p>{say('no_file_yet', desk.now)}</p>\n")


def things(desk):
    """[(text, address)]. A line without an address is something to do outside this tool."""
    try:
        if desk.job == PM:
            return urgent(desk) + the_list(desk) + failed(desk) + decisions(desk) + money_in(desk) + approvals(desk) + second_checks(desk) + holidays_end(desk)
        return urgent(desk) + (the_list(desk) + failed(desk) + approvals(desk) + payees(desk) if desk.job == HF else old_ones(desk))
    except CoreAdminAway:
        return urgent(desk)


def urgent(desk):
    """The differences for which all sending is stopped."""
    stop = desk.tool.stops.now()
    if not stop:
        return []
    rows = [(row, f"/differences/{row['number']}") for row in desk.tool.differences.open_ones() if row["kind"] in (2, 4, 11)]
    texts = {2: "urgent_not_ours", 4: "urgent_other_account", 11: "urgent_unexplained"}
    return [(say(texts[row["kind"]], desk.now, amount=money(row["facts"].get("paid", abs(row["effect"]))), payment=row["payment"]), address) for row, address in rows]


def the_list(desk):
    """The Head of Finance sees it only later in the day, when nobody has released it."""
    found = desk.tool.lists.of_day(desk.today)
    if not found or found["state"] != lists.CLOSED or desk.tool.lists.too_late(desk.now):
        return []
    rows = desk.tool.lists.on(found["number"])
    what = f"{len(rows)} payment{'' if len(rows) == 1 else 's'}, {pounds(sum(row['amount'] for row in rows))}"
    if desk.now >= at(desk.today, "head_finance_told"):
        return [(say("list_not_released", desk.now, what=what), "/lists")]
    return [(say("release_the_list", desk.now, what=what), "/lists")] if desk.job == PM else []


def failed(desk):
    """Our own tax or charges that the bank refused, or that came back, until they are prepared again. The Head of Finance sees the tax, without the button."""
    return [(failed_words(desk, row), f"/payments/{row['number']}", again_button(desk, row)) for row in desk.tool.own.to_prepare_again() if desk.job == PM or row["kind"] == TAX]


def decisions(desk):
    """Payments that need a decision, that came back without a clear reason, or that the bank did not answer. Then the other differences of Payments."""
    tool = desk.tool
    rows = tool.payments.all("state = ?", [p.NEEDS])
    rows.sort(key=lambda row: row["why"] != say("other_account", desk.now))  # another account comes first
    found = [(f"{row['number']}, {row['client'] or row['name']}, {pounds(row['amount'])}. {row['why']}", f"/payments/{row['number']}") for row in rows]
    found += [(say("choose_reason", desk.now, payment=row["number"], client=row["client_id"], reason=(row["reason"] or "no reason").lower()), f"/payments/{row['number']}") for row in tool.returns.not_said()]
    found += [(say("no_answer_next_file", desk.now, payment=row["number"]), f"/payments/{row['number']}") for row in tool.lists.without_answer(desk.now)]
    return found + [(say(f"todo_{row['kind']}", desk.now, payment=row["payment"], day=day(row["due"])), f"/differences/{row['number']}") for row in tool.differences.open_ones() if row["kind"] in (1, 3, 5, 9, 10) and not is_money_in(row)]


def money_in(desk):
    return [(say("decide_money_in", desk.now, amount=pounds(line["pence"]), sender=line["name"], day=day(line["day"])), "/money-in") for _, line in desk.tool.money_in.open_lines()]


def approvals(desk):
    rows = desk.tool.payments.all("state = ?", [p.NEEDS_APPROVAL])
    claims = [(say("approve_claim", desk.now, claim=row["number"], amount=pounds(row["total"])), "/own-payments") for row in desk.tool.duties.claims() if row["state"] == "Needs an approval"] if desk.job == PM else []
    return [(say("approve_own", desk.now, payment=row["number"], kind=row["kind"], amount=pounds(row["amount"])), f"/payments/{row['number']}") for row in rows if desk.job in still_needed(row)] + claims + (payees(desk) if desk.job == PM else [])


def payees(desk):
    return [(say("payee_do_you_agree", desk.now, who=row["by"], payee=desk.tool.payees.get(row["what"])["name"]), "/own-payments") for row in desk.tool.payees.changes() if row["job"] != desk.job]


def second_checks(desk):
    return [(say("second_check_due", desk.now, what=row["what"], day=day(row["second_due"])), "/done") for row in reversed(desk.tool.alone.second_checks_open())]


def holidays_end(desk):
    told = desk.tool.days.told_before()
    return [(told, "")] if told else []


def old_ones(desk):
    """Open for too long."""
    return [(say("open_since", desk.now, day=day(row["opened"]), difference=row["number"], about=row["payment"] or row["line"] or row["account"]), f"/differences/{row['number']}") for row in desk.tool.differences.old(desk.today)]

