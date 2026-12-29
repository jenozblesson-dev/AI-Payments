"""The Tests page of the Payments Manager: run a practice set, read the report, and move the clock of the test copy."""
import threading
from datetime import datetime
from html import escape
from statistics import median

from fastapi import Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import practice
from app.exact import pence
from app.exchange import FileRefused, plain
from app.model import Model
from app.pages import button, message, moment, table
from app.report import items, result_words, to_judge
from app.runs import JUDGED_BY_A_PERSON, NOT_JUDGED, run_and_save
from app.testcopy import CannotMove
from app.texts import say
from app.web import NotFound

SETS = {"payments": ("Payments to check", practice.run_payments), "mornings": ("Four mornings with bank files", practice.run_mornings), "sums": ("Sums and dates", practice.run_sums)}
WITH_THE_AI = {"senders": ("Who sent the money? With the AI model", practice.run_senders), "reasons": ("Why did a payment come back? With the AI model", practice.run_reasons),
               "explanations": ("Explaining the differences of the four mornings. With the AI model", practice.run_explanations),
               "texts": ("The note above the list, the sentence about an unusual payment, and the draft of a question. With the AI model", practice.run_texts)}
MISTAKES = ("Pay twice", "Another amount", "Another account", "A line too few", "A payment of its own", "A charge", "A returned payment", "Money from a sender",
            "No answer, but paid", "No answer, not paid", "No file", "Refuse")

RUNNING = "It is running now, and takes some minutes. Open this page again to see the result."


def may_test(desk):
    return desk.job == "Payments Manager"


def add(app, web):
    web.tabs.append(("/tests", "Tests", may_test))

    def tester(desk=web.reader()):
        if not may_test(desk):
            raise NotFound(desk)
        return desk

    only_payments = Depends(tester)

    def show(desk, problem=""):
        html = message(problem) + joinings_part(web.tool) + copy_part(web.copy, desk) + "<h2>Practice sets</h2>\n<p>Each set runs on a copy that is thrown away afterwards. The real data does not change.</p>\n"
        for key, (name, _) in SETS.items():
            html += f"<h3>{name}</h3>\n" + button("/tests/run", "Run this set", True, which=key) + reports(desk, web.test_runs.all(key))
        for key, (name, _) in WITH_THE_AI.items():
            running = web.ai_run.get(key)
            html += f"<h3>{name}</h3>\n" + (f"<p>{escape(running)}</p>\n" if running else "") + ("" if running == RUNNING else button("/tests/run", "Run this set", True, which=key)) + reports(desk, web.test_runs.all(key), running == RUNNING)
        return web.page(desk, "Tests", html, "/tests")

    @app.get("/tests", response_class=HTMLResponse)
    def tests(desk=only_payments):
        return show(desk)

    def run_beside_it(which):
        """It takes some minutes, so the page does not wait for it."""
        said = ""
        try:
            run_and_save(web.test_runs, which, web.model or Model(), WITH_THE_AI[which][1])
        except practice.ModelStopped:
            said = say("model_not_running", datetime.now())
        except practice.NoTests as problem:
            said = f"{problem}"
        finally:
            web.ai_run[which] = said

    @app.post("/tests/run", response_class=HTMLResponse)
    def run(which: str = Form(""), desk=only_payments):
        if which in WITH_THE_AI:
            if web.ai_run.get(which) != RUNNING:
                web.ai_run[which] = RUNNING
                threading.Thread(target=run_beside_it, args=[which], daemon=True).start()
            return RedirectResponse("/tests", status_code=303)
        if which not in SETS:
            raise NotFound(desk)
        try:
            run_and_save(web.test_runs, which, None, SETS[which][1])
        except practice.NoTests as problem:
            return show(desk, f"{problem}")
        return RedirectResponse("/tests", status_code=303)

    @app.post("/tests/judge")
    def judge(run: int = Form(0), item: str = Form(""), right: str = Form(""), desk=only_payments):
        if not any(one["run"] == run and any(row["item"] == item for row in one["results"]) for part in JUDGED_BY_A_PERSON for one in web.test_runs.all(part)):
            raise NotFound(desk)
        web.test_runs.judge(run, item, right == "yes", desk.name, datetime.now())
        return RedirectResponse("/tests", status_code=303)

    @app.post("/tests/new-copy")
    def new_copy(request: Request, desk=only_payments):
        try:
            web.copy.make_new()
        except FileRefused:
            return show(desk, say("file_refused", desk.now))
        web.switch(request, True)
        return RedirectResponse("/tests", status_code=303)

    @app.post("/tests/clock", response_class=HTMLResponse)
    def clock(to_day: str = Form(""), to_time: str = Form(""), desk=only_payments):
        if not web.copy.tool:
            raise NotFound(desk)
        try:
            problem = web.copy.move(datetime.fromisoformat(f"{to_day}T{to_time}"))
        except ValueError:
            problem = say("choose_day_and_time", desk.now)
        except CannotMove as wrong:
            problem = f"{wrong}"
        except FileRefused:
            problem = say("file_refused", desk.now)
        return show(desk, problem) if problem else RedirectResponse("/tests", status_code=303)

    @app.post("/tests/plan", response_class=HTMLResponse)
    def plan(mistake: str = Form(""), on_day: str = Form(""), payment: str = Form(""), pounds: str = Form(""), name: str = Form(""), sort_code: str = Form(""),
             account_number: str = Form(""), reference: str = Form(""), text: str = Form(""), desk=only_payments):
        if not web.copy.tool or mistake not in MISTAKES:
            raise NotFound(desk)
        try:
            amount = plain(pence(pounds)) if pounds.strip() else ""
        except (ValueError, ArithmeticError):
            return show(desk, say("type_pounds", desk.now))
        if sort_code and not sort_code.startswith("ZZ"):
            return show(desk, say("sort_code_zz", desk.now))
        try:
            web.copy.tool.exchange.plan(mistake=mistake, day=on_day, payment=payment.strip(), pounds=amount, name=name.strip(), sort_code=sort_code.strip(), account_number=account_number.strip(),
                                        reference=reference.strip(), text=text.strip())
        except FileRefused:
            return show(desk, say("file_refused", desk.now))
        return show(desk, f"Planned: {mistake}.")

    @app.post("/test-copy/open")
    def open_copy(request: Request, desk=web.reader()):
        web.switch(request, bool(web.copy.tool))
        return RedirectResponse("/", status_code=303)

    @app.post("/test-copy/leave")
    def leave_copy(request: Request, desk=web.reader()):
        web.switch(request, False)
        return RedirectResponse("/", status_code=303)


def joinings_part(tool):
    """The real data can be joined to the other tools. The test copy and the sets below always have stand-ins."""
    return "<h2>The other tools</h2>\n<ul class=\"dots\">" + "".join(f"<li>{escape(line)}</li>" for line in tool.joinings.lines(tool.now())) + "</ul>\n"


def copy_part(copy, desk):
    html = "<h2>The test copy</h2>\n<p>It is the same tool with its own data. Its clock can be moved forward, up to 26 February 2027. The real data stays on 4 January 2027.</p>\n"
    if not copy.tool:
        return html + button("/tests/new-copy", "Make a test copy")
    now = copy.clock()
    html += f"""<form method="post" action="/tests/clock" class="bar"><label>Move its clock to<input type="date" name="to_day" value="{now:%Y-%m-%d}" min="{now:%Y-%m-%d}" max="2027-02-26" required></label>
<label>Time<input type="time" name="to_time" value="{now:%H:%M}" required></label><button>Move the clock</button></form>
<details class="why"><summary>Plan a mistake of the practice bank</summary>
<form method="post" action="/tests/plan" class="small"><label>Mistake<select name="mistake">{"".join(f"<option>{mistake}</option>" for mistake in MISTAKES)}</select></label>
<label>Day<input type="date" name="on_day" value="{now:%Y-%m-%d}"></label><label>Payment number, or FUND NET for the fund managers<input name="payment"></label><label>Pounds<input name="pounds"></label>
<label>Name of the other side<input name="name"></label><label>Sort code<input name="sort_code" placeholder="ZZ-00-05"></label><label>Account number<input name="account_number"></label>
<label>Reference<input name="reference"></label><label>Text from the bank<input name="text"></label><button>Plan it</button></form></details>
"""
    return html + button("/tests/new-copy", "Throw it away and make a new one", quiet=True)


def reports(desk, runs, running=False):
    """The newest run with its report, and one line for each earlier run."""
    if not runs:
        return "<p>No run yet.</p>\n"
    html = report(desk, runs[0], running)
    if len(runs) > 1:
        html += '<details class="why"><summary>Earlier runs</summary>' + table(["Run on", "Right", "Pass mark", "Result", "Model", "Rules version"], [[moment(run["real_date"]), f"{run['right']} of {run['of']}", f"{run['target']}",
                                                                                 result_words(run), escape(run["model"]), escape(run["rules_version"])] for run in runs[1:]], "Earlier runs") + "</details>\n"
    return html


def report(desk, run, running):
    results = run["results"]
    html = f'<p><strong>{run["right"]} of {run["of"]}</strong> right{" so far" if running or run["passed"] == NOT_JUDGED else ""}. Pass mark: {run["target"]} of {run["set_size"]}.'
    html += f' {run["passed"]}.' if run["passed"] and not run["pretend"] else ""
    html += f' Run on {moment(run["real_date"])}, by the clock of this computer. {escape(run["model"])}. Rules version {escape(run["rules_version"])}.</p>\n'
    if run["pretend"]:
        html += f"<p>{escape(say('run_pretend', desk.now))}</p>\n"
    if not run["finished"] and not running:
        html += f"<p>{escape(say('run_stopped', desk.now))}</p>\n"
    seconds = sorted(row["seconds"] for row in results if row.get("seconds"))
    if seconds:
        html += f"<p>One answer took {median(seconds):.1f} seconds in the middle, and {seconds[-1]:.1f} at the longest.</p>\n"
    if run["passed"] == NOT_JUDGED:
        html += f"<p>{escape(say('run_not_judged', desk.now))}</p>\n" + "".join(to_judge(run, row) for row in results if row["judged"] is None)
    return html + f'<details class="why"><summary>Read the report</summary>{items(results)}</details>\n'
