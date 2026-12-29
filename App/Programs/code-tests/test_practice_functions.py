"""The two practice functions for the linked copies: money of a client arrives on the same day, and a list closes at any hour. Both are off, unless settings.json says "practice_functions": "on"."""
import http.client
import os
import re
import threading
import unittest
from contextlib import closing
from datetime import datetime
from unittest import mock
from urllib.parse import urlencode

from helpers import AppTest, ToolTest, words

import bank  # isort: skip
from app.lists import CannotRelease, fingerprint
from app.rules import SETTINGS

PM = "Payments Manager"


def practice(said="on"):
    return mock.patch.dict(SETTINGS, practice_functions=said)


class MoneyTodayTest(ToolTest):
    def setUp(self):
        super().setUp()
        self.go()

    def pay_in(self, name="Priya Nambiar", pounds="500", reference="FW2001"):
        return bank.Bank(self.folder / "bank-exchange", self.place / "bank-data").pay_in(name, pounds, reference)

    def test_off_nothing_is_read(self):
        self.assertEqual(SETTINGS["practice_functions"], "off")
        line = self.pay_in()
        self.go()
        self.assertIsNone(self.tool.matching.line(line))

    def test_money_is_booked_on_the_same_day_and_once(self):
        with practice():
            line = self.pay_in()
            for _ in range(3):
                self.go()
            self.open()
            self.go()
        found = self.tool.matching.line(line)
        self.assertEqual((found["result"], found["client_id"], found["pence"], found["day"]), ("Booked alone: FW2001", "FW2001", 50000, "2027-01-04"))

    def test_money_without_a_client_number_waits_for_a_person(self):
        with practice():
            line = self.pay_in(reference="SAVINGS")
            self.go()
        self.assertIn("A person decides", self.tool.matching.line(line)["result"])
        self.assertEqual([row["line"] for _, row in self.tool.money_in.open_lines() if row["day"] >= "2027"], [line])

    def test_the_file_of_the_day_holds_it_too_and_books_it_no_second_time(self):
        with practice():
            line = self.pay_in()
            self.go()
            booked = self.tool.matching.line(line)
            self.go("2027-01-05 08:05")
        self.assertEqual(self.tool.matching.line(line), booked)
        self.assertEqual((self.tool.matching.refused(), self.tool.balance.last("Clients' money")["gap"]), ([], 0))
        self.assertEqual(f"{self.tool.matching.last_matched()}", "2027-01-04")

    def test_money_of_today_covers_what_is_invested_today(self):
        """Core admin invests the money on the same day, so the fund managers take it. The money itself must count too, and never twice."""
        invested, day = [0], self.now.date()
        with practice(), mock.patch.object(self.core, "fund_net", lambda day: invested[0]):
            covers = lambda pence: self.tool.matching.holds_enough("Clients' money", [{"number": "P-9999", "from_account": "Clients' money", "amount": pence}], day)  # noqa: E731
            self.assertEqual((covers(410000), covers(410001)), (True, False))
            for paid in (1200000, 800000):
                self.pay_in(pounds=f"{paid // 100}")
                self.go()
                invested[0] -= paid
                self.assertEqual((covers(410000), covers(410001)), (True, False))
            self.assertTrue(self.tool.matching.holds_enough("Fernhaven's payments account", [], day))
            self.go("2027-01-05 08:05")  # now the file of the day holds the same money
            invested[0], day = 0, self.now.date()
            there = self.tool.matching.last_balance("Clients' money")
            self.assertEqual((covers(there), covers(there + 1)), (True, False))

    def test_a_line_that_was_not_finished_goes_on(self):
        with practice():
            line = self.pay_in()
            with mock.patch.object(self.tool.matching, "_place", side_effect=RuntimeError), self.assertRaises(RuntimeError):
                self.tool.run()
            self.assertIsNone(self.tool.matching.line(line)["handled_at"])
            self.go()
        self.assertTrue(self.tool.matching.line(line)["handled_at"])


class AnyHourTest(AppTest):
    def start(self):
        super().start()
        self.laptop = getattr(self, "laptop", datetime(2027, 3, 10, 19, 50))
        self.tool.laptop, self.tool.now = lambda: self.laptop, self.tool._real_time

    def work(self):
        for _ in range(2):
            self.tool.run()
            bank.Bank(self.folder / "bank-exchange", self.place / "bank-data").work()
        self.tool.run()

    def one(self, client="FW2001", at="2027-01-04 19:45"):
        number = self.core.approve(client, 250000, [("teamleader", "Customer Services team leader", at)], 0)
        self.work()
        return number

    def test_off_there_is_no_button_and_no_way_in(self):
        self.one()
        browser = self.sign_in("payments")
        self.assertNotIn("Close a list now", browser.get("/lists").text)
        self.assertEqual(browser.post("/lists/close-now").status_code, 404)

    def test_in_the_evening_a_list_closes_is_released_and_answered(self):
        with practice():
            number, browser = self.one(), self.sign_in("payments")
            self.assertIn("Close a list now (practice)", words(browser.get("/lists")))
            browser.post("/lists/close-now")
            found = self.tool.lists.of_day(self.tool.now().date())
            self.assertEqual((found["state"], found["count"], found["closed_at"]), ("Closed", 1, "2027-01-04 19:50"))
            self.work()  # the bank's last time was at 15:30, and the list still stands
            page = browser.get("/lists").text
            self.assertIn("Release 1 payment", words(page))
            self.assertNotIn("Close a list now", page)  # first this one
            browser.post(f"/lists/{found['number']}/release", data={"seen": fingerprint(self.tool.lists.on(found["number"]))})
            self.work()
            self.assertEqual(self.payment(number)["state"], "Sent")
            second = self.one("FW1004")  # and one more on the same evening
            browser.post("/lists/close-now")
            self.assertEqual([row["number"] for row in self.tool.lists.on(self.tool.lists.of_day(self.tool.now().date())["number"])], [second])

    def test_in_the_morning_too_and_13_00_changes_nothing(self):
        self.laptop = datetime(2027, 3, 10, 9, 0)
        with practice():
            number, browser = self.one(at="2027-01-04 08:30"), self.sign_in("payments")
            browser.post("/lists/close-now")
            found = self.tool.lists.of_day(self.tool.now().date())
            self.laptop = datetime(2027, 3, 10, 13, 5)
            self.work()
            self.assertEqual((self.tool.lists.of_day(self.tool.now().date())["number"], self.payment(number)["list"]), (found["number"], found["number"]))
            self.laptop = datetime(2027, 3, 11, 9, 0)  # a new date: it was not released, so it goes with the next list
            self.work()
            self.assertEqual((self.tool.lists.get(found["number"])["state"], self.payment(number)["state"]), ("Not released in time", "Ready"))

    def test_an_empty_list_is_not_closed_and_only_payments_may(self):
        with practice():
            self.work()
            before = self.tool.lists.all()
            self.assertIn("No payment is ready", words(self.sign_in("payments").post("/lists/close-now")))
            self.assertEqual(self.tool.lists.all(), before)
            self.assertEqual(self.sign_in("headfinance").post("/lists/close-now").status_code, 404)

    def test_the_real_rule_stands_when_it_is_off(self):
        self.laptop = datetime(2027, 3, 10, 12, 0)
        self.one(at="2027-01-04 10:00")
        self.laptop = datetime(2027, 3, 10, 13, 5)
        self.work()
        found = self.tool.lists.of_day(self.tool.now().date())
        self.laptop = datetime(2027, 3, 10, 15, 30)
        with self.assertRaises(CannotRelease):
            self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "Hollis Grant", PM, self.tool.now())

    def test_the_test_copy_keeps_the_real_times(self):
        with practice():
            self.copy.make_new()
            self.assertFalse(self.copy.tool.any_hour)
            self.assertTrue(self.tool.any_hour)


class BankPageTest(ToolTest):
    def setUp(self):
        super().setUp()
        self.go()
        self.server = bank.page(0, self.folder / "bank-exchange", self.place / "bank-data")
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def ask(self, method="GET", headers=None, path="/", **data):
        port = self.server.server_port
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as asked:
            asked.request(method, path, urlencode(data) if data else None, {"Content-Type": "application/x-www-form-urlencoded"} | (headers or {}))
            answer = asked.getresponse()
            return answer.status, answer.read().decode()

    def test_a_client_pays_in_on_the_page(self):
        self.assertIn("The practice bank", self.ask()[1])
        status, page = self.ask("POST", name="Priya Nambiar", pounds="1,500.00", reference="FW2001")
        self.assertEqual(status, 200)
        self.assertIn("1,500.00 pounds from Priya Nambiar arrived", words(page))
        with practice():
            self.go()
        self.assertEqual([row["pence"] for row in self.tool.matching.lines("day = '2027-01-04'")], [150000])

    def test_wrong_input_moves_nothing(self):
        for name, pounds, reference in (("", "5", "x"), ("A", "0", "x"), ("A", "-5", "x"), ("A", "abc", "x"), ("A", "NaN", "x"), ("A", "1.005", "x"), ("A", "10000001", "x"), ("A" * 71, "5", "x")):
            with self.subTest(name=name, pounds=pounds):
                self.assertIn("Nothing was paid", self.ask("POST", name=name, pounds=pounds, reference=reference)[1])
        self.assertEqual(list((self.folder / "bank-exchange" / "from-bank").glob("paid-in-*")), [])

    def test_text_cannot_break_the_page_or_the_file(self):
        page = self.ask("POST", name='<b>A, "B"\r\nC</b>', pounds="5", reference="x,y")[1]
        self.assertNotIn("<b>A", page)
        with practice():
            self.go()
        self.assertEqual([(row["name"], row["reference"]) for row in self.tool.matching.lines("day = '2027-01-04'")], [("<b>A, B C</b>", "x,y")])

    def test_the_page_has_the_common_look_and_nothing_else_to_open(self):
        page = self.ask()[1]
        for address in re.findall(r'(?:href|src)="(/static/[^"]+)"', page):
            self.assertEqual(self.ask(path=address)[0], 200, address)
        self.assertEqual(self.ask(path="/static/../main.py")[0], 403)
        self.assertEqual(self.ask(path="/static/staff.css", headers={"Host": "example.com"})[0], 403)

    def test_windows_may_refuse_a_file_for_a_moment(self):
        real, tries = os.replace, []

        def refuses(half, file):
            tries.append(file)
            if len(tries) < 3:
                raise PermissionError("Access is denied")
            real(half, file)
        with mock.patch.object(bank.os, "replace", refuses):
            self.assertIn("5.00 pounds from A arrived", words(self.ask("POST", name="A", pounds="5", reference="x")[1]))

    def test_another_website_cannot_use_it(self):
        self.assertEqual(self.ask("POST", {"Origin": "http://example.com"}, name="A", pounds="5", reference="x")[0], 403)
        self.assertEqual(self.ask("GET", {"Host": "example.com"})[0], 403)


if __name__ == "__main__":
    unittest.main()
