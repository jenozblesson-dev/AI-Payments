"""Signing in follows the same rules as in the CRM."""
import re
import unittest

from easy_passwords import make_easy
from helpers import PROJECT, AppTest

from app.accounts import staff_list
from app.main import staff_file
from app.texts import say

SIGNED_IN, REFUSED = "Sign out", say("wrong_sign_in", "2027-01-04")


class SignInTest(AppTest):
    def test_every_page_has_the_header_of_the_other_tools(self):
        """The header with the green F, agreed for all staff tools."""
        browser = self.sign_in("payments")
        self.assertIn('<a class="brand" href="/"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>Payments</span></span></a>', browser.get("/").text)
        self.assertEqual(browser.get("/static/logo-green.svg").headers["content-type"], "image/svg+xml")

    def test_the_sign_in_page_of_every_tool(self):
        """The names of the fields and the address of the form are the ones of before."""
        self.set_up()
        browser = self.browser()
        page = browser.get("/sign-in").text
        self.assertIn('<form class="leaf" method="post" action="/sign-in">\n<h1>Payments</h1>\n<label>', page)
        self.assertIn("<h2>Every payment checked, sent and matched</h2>", page)
        self.assertEqual(re.findall(r'<input[^>]* name="(\w+)"', page), ["name", "password"])
        self.assertEqual(re.findall(r'(?:href|src)="([^"]+)"', page), ["/static/sign-in.css", "/static/logo-green.svg", "/static/sign-in.js"])  # not the styles of the other pages
        for file in ("sign-in.css", "sign-in.js"):
            self.assertEqual(browser.get(f"/static/{file}").status_code, 200)
        wrong = browser.post("/sign-in", data={"name": "payments", "password": "wrong"}).text
        self.assertIn(f'</h1>\n<p class="wrong" role="alert">{REFUSED}</p>\n<label>', wrong)
        self.assertNotIn(REFUSED, page)

    def test_the_21_accounts_can_sign_in_except_the_closed_one(self):
        self.set_up()
        staff = staff_list(staff_file())
        self.assertEqual(len(staff), 21)
        for name, _, _, _, status in staff:
            page = self.browser().post("/sign-in", data={"name": name, "password": self.passwords[name]}).text
            with self.subTest(name):
                self.assertEqual((SIGNED_IN in page, REFUSED in page), (status == "Active", status != "Active"))

    def test_the_message_does_not_say_what_was_wrong(self):
        self.set_up()
        wrong = [("leaver", self.passwords["leaver"]), ("service", "wrong"), ("nobody", "wrong"), ("", "")]
        pages = {self.browser().post("/sign-in", data={"name": n, "password": p}).text for n, p in wrong}
        self.assertEqual(len(pages), 1)
        self.assertIn("The sign-in name or password is not correct.", pages.pop())

    def test_nothing_opens_without_signing_in(self):
        self.set_up()
        for address in ("/", "/payments", "/payments/P-0001"):
            answer = self.browser().get(address, follow_redirects=False)
            self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/sign-in"), address)

    def test_five_wrong_passwords_lock_the_account_for_15_minutes(self):
        self.set_up()
        right = {"name": "service", "password": self.passwords["service"]}
        for _ in range(5):
            self.browser().post("/sign-in", data=right | {"password": "wrong"})
        self.assertIn(REFUSED, self.browser().post("/sign-in", data=right).text)
        self.seconds += 15 * 60 - 1
        self.assertIn(REFUSED, self.browser().post("/sign-in", data=right).text)
        self.seconds += 2
        self.assertIn(SIGNED_IN, self.browser().post("/sign-in", data=right).text)

    def test_30_minutes_without_activity_signs_the_person_out(self):
        browser = self.sign_in("service")
        self.seconds += 30 * 60
        self.assertIn(SIGNED_IN, browser.get("/").text)
        self.seconds += 30 * 60 + 1
        self.assertNotIn(SIGNED_IN, browser.get("/").text)

    def test_sign_out_ends_it_at_once(self):
        browser = self.sign_in("service")
        browser.post("/sign-out")
        self.assertNotIn(SIGNED_IN, browser.get("/payments").text)

    def test_passwords_are_shown_once_and_no_file_holds_one(self):
        self.set_up()
        self.assertNotIn("<code>", self.browser().post("/set-up").text)
        files = [file.read_bytes() for file in self.folder.rglob("*") if file.is_file()]
        for name, password in self.passwords.items():
            self.assertFalse(any(password.encode() in file for file in files), name)

    def test_easy_passwords_for_the_made_up_accounts(self):
        """The same in all apps. A closed account still cannot sign in."""
        for _ in range(2):  # without accounts, and with them
            self.assertEqual(len(make_easy(self.staff)), 21)
            self.assertEqual(self.staff.sign_in("service", "service")["name"], "service")
        self.assertIsNone(self.staff.sign_in("leaver", "leaver"))

    def test_the_practice_staff_list_is_the_one_of_the_crm_and_the_head_of_finance(self):
        """The CRM makes Shared/company-staff.xlsx."""
        ours, shared = staff_list(PROJECT / "data" / "practice-staff.xlsx"), PROJECT.parent / "Shared" / "company-staff.xlsx"
        self.assertIn(("headfinance", "Lorna Pike", "Head of Finance", "Finance", "Active"), ours)
        if shared.exists():
            self.assertLessEqual(set(staff_list(shared)), set(ours))


if __name__ == "__main__":
    unittest.main()
