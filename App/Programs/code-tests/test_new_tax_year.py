"""After 6 April 2027 a new tax year begins, and nobody knows its limits yet. Only the money that needs such a limit waits. Everything else goes on."""
import re
import unittest
from unittest import mock

from helpers import TL, AppTest, ToolTest, words

from app import core, own
from app import payments as p
from app.core import FINE, NO_LIMIT_YET
from app.lists import fingerprint
from app.moneyin import ASK, BOOK_IT, NOT_OURS

NOT_KNOWN = "Core admin has no limit for the tax year from 6 April 2027 yet"
NEXT_YEAR = core.YEARLY | {"2027-04-06": {"Stocks and Shares ISA": 20000, "Personal Pension": 60000}}


class NewTaxYearTest(AppTest):
    def setUp(self):
        super().setUp()
        for pounds, name, number, reference in (("600.00", "D ODUYA", "60000002", "FW1002 ISA"), ("1500.00", "V DRESSEN", "60000008", "FW1006"), ("700.00", "NOBODY KNOWN", "60000077", "HELLO")):
            self.plan("Money from a sender", day="2027-04-07", pounds=pounds, name=name, sort_code="ZZ-00-05", account_number=number, reference=reference)
        self.go("2027-04-07 08:05")

    def line(self, name):
        return self.tool.matching.lines("name = ?", [name])[0]

    def waiting(self):
        return {line["name"]: difference for difference, line in self.tool.money_in.open_lines()}

    def item(self, page, amount):
        """The part of the page Money in about this amount."""
        return next(part for part in page.split('<section class="item">') if amount in part)

    def choices(self, page, amount):
        return re.findall(r'name="choice" value="([^"]+)"', self.item(page, amount))

    def test_a_missing_limit_stops_only_what_needs_it(self):
        number = self.core.approve("FW2001", 250000, [("teamleader", TL, "2027-04-07 09:00")])
        self.go("2027-04-07 13:14")
        found = self.tool.lists.of_day(self.now.date())
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)
        self.go("2027-04-08 08:05")
        self.assertEqual(self.payment(number)["state"], p.SENT)
        self.assertEqual(self.line("V DRESSEN")["result"], "Booked alone: FW1006")
        self.assertEqual(self.waiting()["D ODUYA"]["facts"]["checks"], [[3, f"{NOT_KNOWN}."]])
        payments = self.sign_in("payments")
        page = payments.get("/money-in").text
        self.assertIn(NOT_KNOWN.replace("Core", "Policy"), self.item(page, "600.00"))
        self.assertEqual(self.choices(page, "600.00"), [NOT_OURS])
        self.assertEqual(self.choices(page, "700.00"), [BOOK_IT, ASK, NOT_OURS])
        refused = payments.post(f"/money-in/{self.line('D ODUYA')['line']}", data={"choice": ASK, "client": "FW1002"})
        self.assertIn("The client cannot help", words(refused))
        self.assertNotIn("asked", self.waiting()["D ODUYA"]["facts"])

        self.go("2027-04-23 08:05")  # more than 10 working days later
        self.assertEqual([row["name"] for row in self.tool.payments.all("kind = ?", [own.SENT_BACK])], ["G HOLLINSHEAD", "NOBODY KNOWN"])

        with mock.patch.object(core, "YEARLY", NEXT_YEAR):
            self.go("2027-04-26 08:05")
            self.assertEqual(len(self.tool.payments.all("kind = ?", [own.SENT_BACK])), 2)
            page = payments.get("/money-in").text
            self.assertEqual(self.choices(page, "600.00"), [BOOK_IT, NOT_OURS])
            self.assertIn("Policy admin has the limit now", self.item(page, "600.00"))
            payments.post(f"/money-in/{self.line('D ODUYA')['line']}", data={"choice": BOOK_IT, "client": "FW1002"})
        self.assertEqual(self.line("D ODUYA")["result"], "Booked by payments: FW1002")

    def test_an_unknown_sender_whom_a_person_recognised_waits_too(self):
        """The Payments Manager finds the client, and only then we know that the limit is missing."""
        self.go("2027-04-08 08:05")
        payments = self.sign_in("payments")
        page = payments.post(f"/money-in/{self.line('NOBODY KNOWN')['line']}", data={"choice": BOOK_IT, "client": "FW1002"})
        self.assertIn(NOT_KNOWN.replace("Core", "Policy"), words(page))
        self.assertEqual(self.choices(payments.get("/money-in").text, "700.00"), [NOT_OURS])
        self.go("2027-04-23 08:05")
        self.assertEqual([row["name"] for row in self.tool.payments.all("kind = ?", [own.SENT_BACK])], ["G HOLLINSHEAD"])


class AnswerTest(ToolTest):
    def test_the_answer_of_core_admin_has_a_name(self):
        def name(client, pounds, day):
            return self.core.money_in_answer(client, pounds * 100, day).name
        self.assertEqual(name("FW1002", 600, "2027-04-05"), FINE)
        self.assertEqual(name("FW1002", 100, "2027-04-05"), "below_smallest")
        self.assertEqual(name("FW1002", 21000, "2027-04-05"), "isa_year")
        self.assertEqual(name("FW1003", 49000, "2027-04-05"), "pension_year")
        self.assertEqual(self.core.money_in_answer("FW1002", 60000, "2027-04-06"), (NO_LIMIT_YET, NOT_KNOWN))
        self.assertEqual(NO_LIMIT_YET, "limit_not_known")
        self.assertEqual(name("FW1003", 1500, "2027-04-06"), NO_LIMIT_YET)
        self.assertEqual(name("FW1006", 1500, "2027-04-06"), FINE)

    def test_the_limit_after_taking_money_has_no_end_date(self):
        self.core.change_account("FW1003", took_money=1)
        self.assertEqual(self.core.money_in_answer("FW1003", 150000, "2027-04-06").name, FINE)
        self.assertEqual(self.core.money_in_answer("FW1003", 900000, "2027-04-06").name, "pension_year")


if __name__ == "__main__":
    unittest.main()
