"""Shared by the tests: the whole tool in a folder that is thrown away afterwards. The starting data is loaded once, and each test gets its own copy."""
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PROJECT), str(PROJECT / "practice-bank")]
import bank  # noqa: E402
from app.rules import SETTINGS
from app import accounts, main  # noqa: E402
from app.complaints import ComplaintsAgent  # noqa: E402
from app.core import CoreAdmin  # noqa: E402
from app.exact import pence  # noqa: E402
from app.testcopy import TestCopy  # noqa: E402
from app.tool import Tool, busy_moments  # noqa: E402

MONDAY_NOON = datetime(2027, 1, 4, 12, 0)
TL, PM, HEAD = "Customer Services team leader", "Payments Manager", "Head of Customer Services"
_copy = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

SETTINGS["practice_functions"] = "off"  # each test of the practice functions turns them on itself


def finished_copy():
    """A folder with core admin's starting data."""
    folder = Path(_copy.name) / "started"
    if not folder.exists():
        folder.mkdir()
        CoreAdmin(folder / "core-admin-stand-in.sqlite")
    return folder


def on(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


class ToolTest(unittest.TestCase):
    DAYS = []  # nothing happens in core admin by itself. None means: the practice days of 4 to 7 January

    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.place, self.folder, self.now = Path(place.name), Path(place.name) / "app-data", MONDAY_NOON
        shutil.copytree(finished_copy(), self.folder)
        self.open()

    def open(self):
        """Opens the tool. Called again, it is the same tool after it was closed."""
        self.core = CoreAdmin(self.folder / "core-admin-stand-in.sqlite", days=self.DAYS)
        self.tool = Tool(self.folder, clock=lambda: self.now, core_admin=self.core, complaints=ComplaintsAgent(self.folder / "complaints-stand-in.sqlite", days=self.DAYS))

    def go(self, moment=None, bank_open=True):
        """The clock moves, minute by minute where something is due, and the practice bank works beside the tool."""
        until = on(moment) if moment else self.now
        for step in [self.now, *busy_moments(self.now, until), until]:
            self.now = step
            for _ in range(2):
                self.tool.run()
                if bank_open:
                    bank.Bank(self.folder / "bank-exchange", self.place / "bank-data").work()
            self.tool.run()

    def plan(self, mistake, **more):
        self.tool.exchange.plan(mistake=mistake, **more)

    def approve(self, client_id, pounds, *approvals, tax="0", **more):
        """In core admin. Without approvals: the team leader, this morning at 10:00."""
        return self.core.approve(client_id, pence(pounds), approvals or [("teamleader", TL, "2027-01-04 10:00")], pence(tax), **more)

    def payment(self, number):
        return self.tool.payments.get(number)


class AppTest(ToolTest):
    """The pages too. Making 21 scrambled passwords for each test would be slow, so they are made once."""
    def setUp(self):
        super().setUp()
        self.seconds = 1_000_000.0
        self.start()

    def start(self):
        """Starts the app. Called again, it is the same app after it was closed."""
        self.open()
        self.staff = accounts.Accounts(self.folder / "accounts.sqlite", clock=lambda: self.seconds)
        self.copy = TestCopy(self.folder / "test-copy", seconds=0.05)
        self.app = main.create_app(self.tool, self.copy, self.staff, seconds=lambda: self.seconds)

    def browser(self):
        return TestClient(self.app)

    def set_up(self):
        """Passwords exist only while a test runs."""
        if not hasattr(_copy, "passwords"):
            page = self.browser().post("/set-up").text
            _copy.passwords = dict(re.findall(r"<td>(\w+)</td><td>[^<]*</td><td><code>([^<]+)</code></td>", page))
            shutil.copyfile(self.folder / "accounts.sqlite", Path(_copy.name) / "accounts.sqlite")
        shutil.copyfile(Path(_copy.name) / "accounts.sqlite", self.folder / "accounts.sqlite")
        self.passwords = _copy.passwords

    def sign_in(self, name):
        if not self.staff.are_set_up():
            self.set_up()
        browser = self.browser()
        browser.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return browser


class PagesTest(AppTest):
    """Monday at 13:10, with the list closed, and one browser for each person."""
    DAYS = None

    def setUp(self):
        super().setUp()
        self.go("2027-01-04 13:10")
        self.browser_of = {}

    def get(self, name, address):
        self.browser_of.setdefault(name, self.sign_in(name))
        return self.browser_of[name].get(address)

    def post(self, name, address, **data):
        self.browser_of.setdefault(name, self.sign_in(name))
        return self.browser_of[name].post(address, data=data)

    def seen(self, name="payments"):
        return re.search(r'name="seen" value="(\w+)"', self.get(name, "/lists").text)[1]


def words(page):
    """What a person reads on a page, without the code around it."""
    text = page if isinstance(page, str) else page.text
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text.split("<body>")[-1]))).strip()
