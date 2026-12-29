"""The web pages: signing in and the home page. Every text from a record is made safe before it reaches the browser."""
import threading
import time
import traceback
from datetime import datetime
from html import escape
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import accounts, alone_pages, list_pages, matching_pages, money_pages, needs_you, pages, payment_pages, record_pages, tests_page
from app.exchange import FileRefused
from app.own import NotAllowed, NotThisPerson
from app.pages import table
from app.testcopy import TestCopy
from app.texts import say
from app.tool import Tool
from app.web import COOKIE, NotFound, Web

PROJECT = Path(__file__).resolve().parent.parent
PORT = 8006  # 8000 to 8005 belong to the other tools


def staff_file():
    """The CRM makes the company's one list. Until it has the 21st account, the Head of Finance, this tool uses its practice copy."""
    shared = PROJECT.parent / "Shared" / "company-staff.xlsx"
    has_all = shared.exists() and any(row[0] == "headfinance" for row in accounts.staff_list(shared))
    return shared if has_all else PROJECT / "data" / "practice-staff.xlsx"


def create_app(tool, copy, staff, seconds=time.time):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=pages.STATIC))
    web = Web(app, tool, copy, staff, seconds)
    web.handle_errors()

    @app.middleware("http")
    async def only_our_own_files(request, call_next):
        answer = await call_next(request)
        answer.headers["Content-Security-Policy"] = pages.ONLY_OURS
        answer.headers["X-Content-Type-Options"] = "nosniff"
        if not request.url.path.startswith("/static"):
            answer.headers["Cache-Control"] = "no-store"  # so that nobody sees a client with the Back button after signing out
        return answer

    # Signing in

    @app.get("/set-up", response_class=HTMLResponse)
    def set_up_page():
        if staff.are_set_up():
            return RedirectResponse("/sign-in", status_code=303)
        return pages.page("Set up the accounts", """<div class="small"><p>This creates a password for each made-up person. The passwords are shown
once, on the next page. Have your password manager or a sheet of paper ready.</p>
<form method="post" action="/set-up"><button>Create the passwords</button></form></div>""")

    @app.post("/set-up", response_class=HTMLResponse)
    def set_up():
        listed = accounts.staff_list(staff_file())
        try:
            passwords = staff.set_up(listed)
        except accounts.AlreadySetUp:
            return RedirectResponse("/sign-in", status_code=303)
        jobs = {row[0]: row[2] for row in listed}
        rows = [[escape(name), escape(jobs[name]), f"<code>{password}</code>"] for name, password in passwords.items()]
        return pages.page("The passwords", """<p><strong>This page cannot be opened again.</strong> Copy the passwords to a safe place now, not into a
file in the project folder. The app keeps only a scrambled form of them.</p>
""" + table(["Sign-in name", "Job", "Password"], rows) + '<p><a href="/sign-in">Go to Sign in</a></p>')

    @app.get("/sign-in", response_class=HTMLResponse)
    def sign_in_page():
        return pages.sign_in() if staff.are_set_up() else RedirectResponse("/set-up", status_code=303)

    @app.post("/sign-in", response_class=HTMLResponse)
    def sign_in(name: str = Form(""), password: str = Form("")):
        account = staff.sign_in(name.strip(), password)
        if not account:
            return pages.sign_in(say("wrong_sign_in", tool.now()))
        answer = RedirectResponse("/", status_code=303)
        answer.set_cookie(COOKIE, web.sign_in(account), httponly=True, samesite="strict")
        return answer

    @app.post("/sign-out")
    def sign_out(request: Request):
        web.signed_in.pop(request.cookies.get(COOKIE), None)
        return RedirectResponse("/sign-in", status_code=303)

    # Home

    web.waiting = needs_you.waiting

    def home_page(desk, problem=""):
        return web.page(desk, "Home", f'<p class="note">{desk.today:%A} {pages.day(desk.today)}</p>\n' + problem + (needs_you.part(desk) or payment_pages.find_form()), heading=f"Good day, {desk.account['person'].split()[0]}")

    @app.get("/", response_class=HTMLResponse)
    def home(desk=web.desk()):
        if "D" not in desk.may.groups:
            return web.page(desk, "Home", f"<p>{say("not_your_team", desk.now)}</p>\n")
        return home_page(desk)

    @app.post("/working-day", response_class=HTMLResponse)
    def working_day(answer: str = Form(""), desk=web.reader()):
        try:
            with desk.tool.lock:
                desk.tool.days.answer(answer, desk.name, desk.job, desk.now)
                desk.tool.run()
        except NotThisPerson:
            raise NotFound(desk) from None
        except FileRefused:
            return home_page(desk, pages.message(say("file_refused", desk.now)))
        except NotAllowed as problem:
            return home_page(desk, pages.message(f"{problem}"))
        return RedirectResponse("/", status_code=303)

    list_pages.add(app, web)
    payment_pages.add(app, web)
    matching_pages.add(app, web)
    money_pages.add(app, web)
    alone_pages.add(app, web)
    record_pages.add(app, web)
    tests_page.add(app, web)
    app.state.web = web
    return app


def every_two_seconds(tool, copy):
    while True:
        for one in (tool, copy.tool):
            try:
                if one:
                    one.run()
            except Exception:  # the next look tries it again. The page shows what is still open
                traceback.print_exc()
        time.sleep(2)


def read_beside_it(tool, copy):
    """The AI model takes some seconds for each line, so it works in a thread of its own."""
    while True:
        for one in (tool, copy.tool):
            try:
                if one:
                    one.reader.work()
                    one.explainer.work()
            except Exception:
                traceback.print_exc()
        time.sleep(3)


if __name__ == "__main__":
    import sys
    import webbrowser

    import uvicorn

    folder = PROJECT / "app-data"
    the_tool, the_copy = Tool(folder, laptop=datetime.now), TestCopy(folder / "test-copy")
    the_tool.run()
    for work in (every_two_seconds, read_beside_it):
        threading.Thread(target=work, args=[the_tool, the_copy], daemon=True).start()
    if "--open" in sys.argv:  # the file "Start payments"
        threading.Timer(2, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    uvicorn.run(create_app(the_tool, the_copy, accounts.Accounts(folder / "accounts.sqlite")), host="127.0.0.1", port=PORT)
