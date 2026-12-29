"""What every page needs: who is signed in, what this person may see, and the frame around the page."""
import secrets
from dataclasses import dataclass
from html import escape

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import access, pages
from app.dates import when_in_words
from app.runs import TestRuns
from app.texts import say
from app.tool import Tool

SIGNED_OUT_AFTER = 30 * 60  # seconds without activity
COOKIE = "payments_signed_in"  # the apps share one address, so each has a cookie name of its own


class SignInNeeded(Exception):
    pass


class NotOpen(Exception):
    def __init__(self, desk):
        self.desk = desk


class NotFound(Exception):
    """Also used for what a person may not see, so that nobody can find out that it exists."""
    def __init__(self, desk):
        self.desk = desk


@dataclass
class Desk:
    """One person at work: who it is, what this person may see, and the tool."""
    account: dict
    may: access.Access
    tool: Tool
    in_copy: bool = False

    @property
    def name(self):
        return self.account["name"]

    @property
    def job(self):
        return self.account["job"]

    @property
    def now(self):
        return self.tool.now()

    @property
    def today(self):
        return self.now.date()


class Web:
    def __init__(self, app, tool, copy, staff, seconds):
        self.app, self.tool, self.copy, self.staff, self.seconds = app, tool, copy, staff, seconds
        self.test_runs, self.ai_run, self.model = TestRuns(tool.database), {}, None  # a pretend model takes the place of None in the tests
        self.signed_in = {}  # {secret in the browser's cookie: [sign-in name, time of the last activity, works in the test copy or not]}
        self.waiting = lambda desk: {}  # {address of a tab: how many things wait there for this person}
        self.tabs = [("/", "Home", lambda desk: True)]  # each part of the app adds its own

    def page(self, desk, title, body, tab="/", heading="", words=""):
        tabs = [(address, name) for address, name, open_to in self.tabs if open_to(desk)]
        return pages.page(title, body, desk.account, tabs, tab, self._banner(desk), heading, self.waiting(desk), words if "D" in desk.may.groups else None)

    def _banner(self, desk):
        """The test copy looks different on every page, so nobody takes it for the real data."""
        if desk.in_copy:
            return f'<div class="strip copy"><strong>Test copy.</strong> Its clock says {when_in_words(desk.now)}. {pages.button("/test-copy/leave", "Go to the real data", quiet=True)}</div>'
        if self.copy.tool and desk.may.groups:
            return f'<div class="copy plain">Real data, {when_in_words(desk.now)}. {pages.button("/test-copy/open", "Go to the test copy", quiet=True)}</div>'
        return ""

    def sign_in(self, account):
        key = secrets.token_urlsafe(32)
        self.signed_in[key] = [account["name"], self.seconds(), False]
        return key

    def desk(self):
        """The person behind the cookie. A closed account, or a new job, counts at once."""
        def find(request: Request):
            key = request.cookies.get(COOKIE)
            name, last, in_copy = self.signed_in.get(key, (None, 0, False))
            account = self.staff.get(name) if name and self.seconds() - last <= SIGNED_OUT_AFTER else None
            if not account:
                self.signed_in.pop(key, None)
                raise SignInNeeded
            in_copy = bool(in_copy and self.copy.tool)
            self.signed_in[key] = [name, self.seconds(), in_copy]
            return Desk(account, access.of(account), self.copy.tool if in_copy else self.tool, in_copy)
        return Depends(find)

    def switch(self, request, in_copy):
        self.signed_in[request.cookies[COOKIE]][2] = in_copy

    def reader(self, group="D"):
        """A person who may see this group of data."""
        def find(desk=self.desk()):
            if group not in desk.may.groups:
                raise NotOpen(desk) if group == "D" else NotFound(desk)
            return desk
        return Depends(find)

    def handle_errors(self):
        @self.app.exception_handler(SignInNeeded)
        def sign_in_needed(request, error):
            return RedirectResponse("/sign-in" if self.staff.are_set_up() else "/set-up", status_code=303)

        @self.app.exception_handler(NotOpen)
        def not_open(request, error):
            return HTMLResponse(self.page(error.desk, "Payments", f"<p>{say("not_your_team", error.desk.now)}</p>\n"), status_code=403)

        @self.app.exception_handler(NotFound)
        def not_found(request, error):
            return HTMLResponse(self.page(error.desk, "Not found", f"<p>{escape(say("nothing_found", error.desk.now))}</p>\n"), status_code=404)
