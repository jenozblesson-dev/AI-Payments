"""Today's list, and the older ones. From top to bottom: the release beside the steps, the note, what is unusual, all payments and the 6 release checks."""
from datetime import datetime
from html import escape

from fastapi import Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app import lists
from app import payments as p
from app.checks import SEND
from app.core import CoreAdminAway
from app.dates import in_words
from app.exchange import FileRefused
from app.lists import CannotRelease, fingerprint
from app.own import HF, PM, NotThisPerson
from app.pages import button, day, message, moment, money, panel, pounds, table, way
from app.payment_pages import link, who
from app.texts import say
from app.web import NotFound


def sees_lists(desk):
    return "U" in desk.may.groups and not desk.may.only_compensation and not desk.may.one_at_a_time


def add(app, web):
    web.tabs.append(("/lists", "Today's list", sees_lists))

    def show(desk, found, problem="", status=200):
        title = f"Today's list, {in_words(desk.today)}" if not found or found["day"] == f"{desk.today}" else f"The list of {day(found['day'])}"
        return HTMLResponse(web.page(desk, title, message(problem) + (list_page(desk, found) if found else open_list(desk)) + close_now_part(desk) + older(desk), "/lists"), status_code=status)

    def allowed(desk, jobs=None):
        if not sees_lists(desk) or (jobs and desk.job not in jobs):
            with desk.tool.database.change() as db:
                desk.tool.record.add(db, desk.now, desk.name, "Refused: a page of the day's list", "Release" if jobs else "")
            raise NotFound(desk)

    @app.get("/lists", response_class=HTMLResponse)
    def today(desk=web.reader()):
        allowed(desk)
        return show(desk, desk.tool.lists.of_day(desk.today))

    @app.post("/lists/close-now", response_class=HTMLResponse)
    def close_now(desk=web.reader()):
        allowed(desk, (PM,))
        if not desk.tool.any_hour:
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                desk.tool.lists.close_now(desk.name, desk.now)
        except CannotRelease as problem:
            return show(desk, desk.tool.lists.of_day(desk.today), f"{problem}")
        return RedirectResponse("/lists", status_code=303)

    @app.get("/lists/{number}", response_class=HTMLResponse)
    def one(number: str, desk=web.reader()):
        allowed(desk)
        found = desk.tool.lists.get(number)
        if not found:
            raise NotFound(desk)
        return show(desk, found)

    @app.get("/lists/{number}/release", response_class=HTMLResponse)
    def direct_link(number: str, desk=web.reader()):
        allowed(desk, (PM, HF))
        return RedirectResponse(f"/lists/{number}", status_code=303)

    @app.post("/lists/{number}/release", response_class=HTMLResponse)
    def release(number: str, seen: str = Form(""), without_file: str = Form(""), desk=web.reader()):
        allowed(desk, (PM, HF))
        try:
            with desk.tool.lock:
                desk.tool.lists.release(number, seen, desk.name, desk.job, desk.now, bool(without_file))
        except NotThisPerson:
            return show(desk, desk.tool.lists.get(number), say("head_finance_later", desk.now), 403)
        except FileRefused:
            return show(desk, desk.tool.lists.get(number), say("file_refused", desk.now))
        except (CannotRelease, CoreAdminAway) as problem:
            return show(desk, desk.tool.lists.get(number), f"{problem}" or say("core_away", desk.now))
        return RedirectResponse(f"/lists/{number}", status_code=303)

    @app.post("/lists/{number}/{step}", response_class=HTMLResponse)
    def one_payment(number: str, step: str, payment: str = Form(""), desk=web.reader()):
        allowed(desk, (PM, HF))
        steps = {"take-off": desk.tool.lists.take_off, "put-back": desk.tool.lists.put_back}
        if step not in steps:
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                steps[step](payment, desk.name, desk.now)
        except CannotRelease as problem:
            return show(desk, desk.tool.lists.get(number), f"{problem}")
        return RedirectResponse(f"/lists/{number}", status_code=303)


def count_words(rows):
    return f"{len(rows)} payment{'' if len(rows) == 1 else 's'}"


def open_list(desk):
    """Before the list closes: what will be on it as it stands."""
    rows, days = desk.tool.payments.all("state = 'Ready'"), desk.tool.days
    if not days.working_days(desk.today, desk.today):
        return message(say("list_waits_for_the_day" if days.question() else "no_working_day", desk.now)) + (payments_table(desk, rows) if rows else "")
    return (f"<p>{say('list_open', desk.now, payments=count_words(rows), amount=pounds(sum(row['amount'] for row in rows)))}</p>\n"
            + (payments_table(desk, rows) if rows else ""))


def note(desk, rows):
    """Written by code. The AI writes it from the same facts, and this one stands there until then, or when the AI is not running."""
    same_day = [row for row in rows if row["same_day"]]
    words = f"{count_words(rows)}, {pounds(sum(row['amount'] for row in rows))}."
    if same_day:
        words += f" Same-day: {', '.join(row['client'] for row in same_day)}."
    first = sum(is_first(desk, row) for row in rows)
    if first:
        words += f" {say('one_first_payment', desk.now) if first == 1 else say('first_payments', desk.now, payments=count_words(range(first)))}"
    return words + ("" if any(desk.tool.checks.decisions(row["number"]) for row in rows) else f" {say('nothing_unusual', desk.now)}")


def list_page(desk, found):
    tool, number = desk.tool, found["number"]
    rows = tool.lists.on(number)
    if found["state"] == lists.EMPTY:
        return f"<p>{say('list_empty', desk.now, when=moment(found['closed_at']))}</p>\n"
    if found["state"] == lists.NOT_RELEASED:
        return message(say("not_sent_in_time", desk.now))
    if desk.job in (PM, HF) and found["state"] == lists.CLOSED:
        tool.lists.opened(number, desk.name, desk.now)
    written = tool.explainer.of(number, tool.explainer.about_list(rows)[0])
    checks = tool.lists.release_checks(found, desk.now) if found["state"] == lists.CLOSED else []
    html = f'<div class="top">{release_part(desk, found, rows, checks)}{way(steps(desk, found, rows))}</div>\n'
    html += f'<p class="worth">{escape(written or note(desk, rows))}</p>\n' + (f'<p class="note">{escape(say("written_by_the_ai", desk.now))}</p>\n' if written else "")
    if found["changed"] and found["state"] == lists.CLOSED:
        html += message(say("payment_left_the_list", desk.now))
    if found["state"] != lists.CLOSED:
        html += f"<p>Released by {escape(found['released_by'])} on {moment(found['released_at'])}{', without the bank file of the day before' if found['without_file'] else ''}. {answers(desk, rows)}</p>\n"
    html += "<h2>Unusual</h2>\n" + unusual(desk, rows) + first_payments(desk, rows) + "<h2>All payments</h2>\n" + payments_table(desk, rows, found)
    if found["state"] == lists.CLOSED:
        off = tool.lists.off(number)
        if off:
            html += "<h2>Taken off</h2>\n" + "".join(f"<p>{link(row)}, {who(row)}, {pounds(row['amount'])}</p>\n" + (button(f"/lists/{number}/put-back", f"Put {row['number']} back", True, payment=row["number"])
                                                      if desk.job in (PM, HF) and row["state"] == "Ready" else "") for row in off)
        html += "<h2>The 6 release checks</h2>\n" + table(["Check", "Result", "Why not"], [[escape(name), "Yes" if right else "<strong>No</strong>", escape(why)] for name, right, why in checks])
    return html


def answers(desk, rows):
    waiting = [row["number"] for row in rows if row["state"] == "At the bank, no answer yet"]
    refused = [row["number"] for row in rows if row["state"] == "Refused by the bank"]
    if waiting:
        return say("no_answer_from_bank", desk.now, payments=", ".join(waiting))
    return "The bank accepted " + ("everything." if not refused else f"the others and refused {', '.join(refused)}.")


def unusual(desk, rows):
    """What a person decided."""
    decided = [f"<li>{link(row)}, {who(row)}: {escape(one['why'])} {escape(one['by'])} chose \"{SEND}\". {escape(one['how'])}.</li>" for row in rows
               for one in desk.tool.checks.decisions(row["number"]) if one["choice"] == SEND]
    return f'<ul class="dots">{"".join(decided)}</ul>\n' if decided else "<p>Nothing.</p>\n"


def is_first(desk, row):
    return bool(row["client_id"]) and desk.tool.never_paid(row)


def first_payments(desk, rows):
    """Each bank account that we have never paid before. It is worth a look, and it is not unusual."""
    new = "".join(f"<li>{link(row)}, {who(row)}, ending {row['account_number'][-4:]}</li>" if "Q" in desk.may.groups else f"<li>{link(row)}, {who(row)}</li>" for row in rows if is_first(desk, row))
    return f'<h2>First payment to this account</h2>\n<ul class="dots">{new}</ul>\n' if new else ""


def payments_table(desk, rows, found=None):
    can_change = found and found["state"] == lists.CLOSED and desk.job in (PM, HF)
    heading = ["Payment", "To", "What", "Pounds", "Approved by"] + (["Account"] if "Q" in desk.may.groups else []) + ([""] if can_change else ["State"])
    lines = []
    for row in rows:
        line = [link(row), who(row), escape(row["kind"]) + (", <strong>same-day</strong>" if row["same_day"] else ""), money(row["amount"]), escape(", ".join(a["by"] for a in row["approvals"]))]
        line += [f'ending {row["account_number"][-4:]}'] if "Q" in desk.may.groups else []
        line += [button(f"/lists/{found['number']}/take-off", "Take off", True, payment=row["number"]) if can_change else escape(row["state"])]
        lines.append(line)
    return table(heading, lines, "Payments on the list", numbers={3})


def steps(desk, found, rows):
    """How far the list of a day is."""
    at_time, released = lambda text: f"{datetime.fromisoformat(text):%H:%M}", found["state"] != lists.CLOSED  # noqa: E731
    answered = released and not any(row["state"] == p.NO_ANSWER for row in rows)
    return [(True, say("way_closed", desk.now, when=at_time(found["closed_at"]))),
            (released, say("way_released", desk.now, who=found["released_by"], when=at_time(found["released_at"])) if released else say("way_any_hour" if desk.tool.any_hour else "way_release", desk.now)),
            (answered, say("way_answered" if answered else "way_answers", desk.now))]


def release_part(desk, found, rows, checks):
    """The green panel: what goes out, whether everything is right, and the one button."""
    amount = pounds(sum(row["amount"] for row in rows))
    if found["state"] != lists.CLOSED:
        return panel("Released", amount, f"{count_words(rows)}. {answers(desk, rows)}")
    wrong = [name for name, right, _ in checks if not right]
    said = say("not_right_yet", desk.now, why=" ".join(why or f"{name}: No." for name, right, why in checks if not right)) if wrong else say("all_checks_right", desk.now)
    more, acts = release_step(desk, found, rows, wrong)
    return panel("Release", amount, f"{count_words(rows)}. {escape(said)}{f' {more}' if more else ''}", acts)


def release_step(desk, found, rows, wrong):
    """(more words, the button). Without a button the words say why."""
    if desk.job not in (PM, HF):
        return say("manager_releases", desk.now), ""
    if not desk.tool.lists.may_release(desk.job, found, desk.now):
        return say("head_finance_later", desk.now), ""
    if desk.tool.lists.too_late(desk.now):
        return say("not_sent_in_time", desk.now), ""
    what, address, seen = f"{count_words(rows)}, {pounds(sum(row['amount'] for row in rows))}", f"/lists/{found['number']}/release", fingerprint(rows)
    if not wrong:
        return "", button(address, f"Release {what}", seen=seen)
    if wrong == [lists.CHECKS[2]] and desk.job == PM and desk.tool.lists.once_without_file(desk.tool.matching.missing_files(desk.today), desk.today):
        return "", button(address, f"Release once without the bank's file: {what}", seen=seen, without_file="yes")
    return "", f'<button disabled>Release {what}</button><p class="note">{say("release_is_off", desk.now)}</p>'


def close_now_part(desk):
    """The practice function. Not while a closed list still waits for its release."""
    found = desk.tool.lists.of_day(desk.today)
    if desk.job != PM or not desk.tool.any_hour or (found and found["state"] == lists.CLOSED):
        return ""
    ready = desk.tool.payments.all("state = 'Ready' AND list IS NULL")
    return f"<h2>Practice</h2>\n<p>{say('close_now', desk.now, payments=count_words(ready))}</p>\n" + button("/lists/close-now", "Close a list now (practice)", True)


def older(desk):
    rows = [row for row in desk.tool.lists.all() if row != desk.tool.lists.of_day(desk.today)]
    if not rows:
        return ""
    return "<h2>Other lists</h2>\n" + table(["List", "Day", "Payments", "Pounds", "State", "Released by", "At"],
                                            [[f'<a href="/lists/{row["number"]}">{row["number"]}</a>', day(row["day"]), f"{row['count']}", money(row["total"]), escape(row["state"]), escape(row["released_by"] or ""),
                                              f"{datetime.fromisoformat(row['released_at']):%H:%M}" if row["released_at"] else ""] for row in rows], "Other lists", numbers={2, 3})
