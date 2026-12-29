"""Done by the AI: everything that was done alone or suggested, the second checks and the two switches. And the stop of all sending, on Home."""
from datetime import datetime
from html import escape

from fastapi import Form
from fastapi.responses import HTMLResponse, RedirectResponse

from app.alone import BOOKING, MISTAKES, NEEDED, READING, RIGHT, SUGGESTED, WHY_ON, WRONG, NotPossible
from app.own import PM, NotThisPerson
from app.pages import button, day, message, moment, table
from app.stops import WHAT_WAS_DONE, who_starts
from app.texts import say
from app.web import NotFound

WHAT_IT_DOES = {BOOKING: "booking_does", READING: "reading_does"}  # the names of the texts


def add(app, web):
    web.tabs.append(("/done", "Done by the AI", lambda desk: "W" in desk.may.groups))

    def show(desk, problem=""):
        return web.page(desk, "Done by the AI", message(problem) + done_page(desk), "/done")

    @app.get("/done", response_class=HTMLResponse)
    def done(desk=web.reader("W")):
        return show(desk)

    def change(desk, step):
        if desk.job != PM:
            with desk.tool.database.change() as db:
                desk.tool.record.add(db, desk.now, desk.name, "Refused: a switch or a second check")
            raise NotFound(desk)
        try:
            with desk.tool.lock:
                step()
        except NotPossible as problem:
            return show(desk, f"{problem}")
        return RedirectResponse("/done", status_code=303)

    @app.post("/done/switch", response_class=HTMLResponse)
    def switch(switch: str = Form(""), to: str = Form(""), reason: str = Form(""), desk=web.reader()):
        return change(desk, lambda: desk.tool.alone.turn(switch, to == "On", desk.name, desk.now, reason))

    @app.post("/done/{number}/second-check", response_class=HTMLResponse)
    def second_check(number: int, result: str = Form(""), mistake: str = Form(""), desk=web.reader()):
        return change(desk, lambda: desk.tool.alone.second_check(number, result, mistake, desk.name, desk.now))

    @app.post("/sending/stop")
    def stop(desk=web.reader()):
        if desk.job not in who_starts(desk.today):
            raise NotFound(desk)
        with desk.tool.lock, desk.tool.database.change() as db:
            desk.tool.stops.stop(db, desk.now, desk.name, say("stopped_by_hand", desk.now, who=desk.name))
        return RedirectResponse("/", status_code=303)

    @app.post("/sending/start")
    def start(done: str = Form(""), desk=web.reader()):
        try:
            with desk.tool.lock:
                desk.tool.stops.start_again(desk.now, desk.name, desk.job, done)
        except NotThisPerson:
            raise NotFound(desk) from None
        return RedirectResponse("/", status_code=303)


def done_page(desk):
    alone, changes = desk.tool.alone, desk.job == PM
    html = "<h2>Second checks</h2>\n"
    waiting = alone.second_checks_open()
    html += "".join(second_check_form(row, changes) for row in reversed(waiting)) if waiting else "<p>None is needed.</p>\n"
    html += "<h2>Switches</h2>\n" + "".join(switch_form(desk, switch, changes) for switch in (BOOKING, READING))
    uses = alone.uses()
    if uses:
        html += table(["When", "Switch", "To", "Who", "Why"], [[moment(row["at"]), row["switch"], row["state"], escape(row["by"]), escape(row["reason"])] for row in uses], "Uses of the switches")
    rows = alone.all()
    return html + "<h2>Everything it did or suggested</h2>\n" + (lines(rows) if rows else "<p>Nothing yet.</p>\n")


def lines(rows):
    return table(["No.", "When", "Job", "What", "About", "From what", "Checks that were true", "Second check, or what the person did", "Undone", "Made by"],
                 [[row["number"], f'<span class="nowrap">{moment(row["at"])}</span>', f"{row['job']}, {row['how'].lower()}", escape(row["what"]), escape(row["item"]), escape(row["source"]), escape(row["checks"] or ""), escape(result(row)),
                   row["undone"] if row["how"] != SUGGESTED else "", f"{row['made_by']}{', ' + row['model'] if row['model'] else ''}, rules {row['rules']}"] for row in rows], "Everything it did or suggested")


def result(row):
    if row["how"] == SUGGESTED:
        if not row["decision"]:
            return "Not decided yet"
        looked = (datetime.fromisoformat(row["decided_at"]) - datetime.fromisoformat(row["opened_at"])).seconds if row["opened_at"] else None
        return f"{row['decision']}, {row['decided_by']}, {moment(row['decided_at'])}" + (f", {looked} seconds after the page was opened" if looked is not None else "")
    if row["second_by"]:
        return f"{row['second_check']}{': ' + row['mistake'] if row['mistake'] else ''}, {row['second_by']}, {moment(row['second_at'])}"
    return "Second check needed" if row["second_check"] == NEEDED else row["second_check"]


def second_check_form(row, changes):
    html = f'<section class="item"><p><strong>{escape(row["what"])}</strong>, {moment(row["at"])}. {escape(row["source"])}. {escape(row["checks"])}. Until {day(row["second_due"])}.</p>\n'
    if changes:
        options = "".join(f"<option>{mistake}</option>" for mistake in MISTAKES)
        html += (f'<form method="post" action="/done/{row["number"]}/second-check" class="row"><button name="result" value="{RIGHT}">It is right</button>'
                 f'<label>Kind of mistake<select name="mistake"><option value="">Choose</option>{options}</select></label><button class="quiet" name="result" value="{WRONG}">It is wrong</button></form>\n')
    return html + "</section>\n"


def switch_form(desk, switch, changes):
    alone = desk.tool.alone
    on = alone.is_on(switch)
    html = f'<p><strong>{switch} is {"on" if on else "off"}.</strong> {say(WHAT_IT_DOES[switch], desk.now)}</p>\n'
    if not changes:
        return html
    if on:
        return html + button("/done/switch", f"Switch off {switch[0].lower()}{switch[1:]}", True, switch=switch, to="Off")
    options = "".join(f"<option>{why}</option>" for why in WHY_ON)
    return html + (f'<form method="post" action="/done/switch" class="row"><input type="hidden" name="switch" value="{switch}"><input type="hidden" name="to" value="On">'
                   f'<label>Why can it be switched on again?<select name="reason"><option value="">Choose</option>{options}</select></label><button>Switch it on</button></form>\n')


# On Home

def sending(desk):
    """Stopping is one click for the two people. Starting again needs both of them, and what was done."""
    if desk.job not in who_starts(desk.today):
        return ""
    stop = desk.tool.stops.now()
    if not stop:
        return "<h2>Sending</h2>\n<p>Sending is on.</p>\n" + button("/sending/stop", "Stop all sending", True)
    if desk.job in stop["agreed"]:
        other = next(job for job in who_starts(desk.today) if job != desk.job)
        return f"<h2>Sending</h2>\n<p>You agreed to switch it on again: \"{escape(stop['agreed'][desk.job][1])}\". It waits for the {other}.</p>\n"
    agreed = "".join(f"<p>{escape(by)} agreed: \"{escape(done)}\".</p>\n" for by, done in stop["agreed"].values())
    ways = "".join(f'<label class="choice"><input type="radio" name="done" value="{escape(way)}" required> {escape(way)}</label>' for way in WHAT_WAS_DONE)
    return f'<h2>Sending</h2>\n{agreed}<form method="post" action="/sending/start"><fieldset><legend>What was done?</legend>{ways}</fieldset><div class="row"><button>{"Switch sending on again" if agreed else "Agree to switch it on again"}</button></div></form>\n'
