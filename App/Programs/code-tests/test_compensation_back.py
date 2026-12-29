"""A possible death after a payment came back, and the word for a cancelled payment. A possible death goes to Client Care at once, and a complaint handler reads only "Came back"."""
import unittest

from helpers import TL, PagesTest, words
from test_reading import Pretend
from week import WeekTest

from app import model as ai
from app import own
from app import payments as p
from app.exact import pence
from app.payments import for_the_client


class CompensationBackTest(WeekTest, PagesTest):
    DAYS = []

    def came_back(self, text):
        self.tool.complaints.approve("CMP-0001", "FW1001", pence(100), [("teamleader", TL, "2027-01-04 09:30")])
        self.go()
        number = self.tool.payments.all("kind = ?", [own.COMPENSATION])[0]["number"]
        self.release(5)
        self.plan("A returned payment", day="2027-01-06", payment=number, text=text)
        self.go("2027-01-07 08:05")
        self.assertEqual(self.payment(number)["state"], p.CAME_BACK)
        return number

    def test_a_death_on_the_word_list_goes_to_client_care(self):
        number = self.came_back("BENE DECEASED")
        self.assertEqual([(task["team"], task["client_id"], task["message_to_client"]) for task in self.core.tasks()], [("Client Care", "FW1001", "")])
        self.assertEqual(self.tool.complaints.payment("CMP-0001")["state"], p.CAME_BACK)
        self.assertEqual(for_the_client(self.payment(number)), "Came back")
        self.go("2027-01-08 08:05")
        self.assertEqual(len(self.core.tasks()), 1)

    def test_another_reason_makes_no_task_before_the_click(self):
        number = self.came_back("ACCOUNT CLOSED")
        self.assertEqual(self.core.tasks(), [])
        self.tool.returns.choose(number, "Account closed", "payments", own.PM, self.now)
        self.assertEqual([task["team"] for task in self.core.tasks()], ["Customer Services"])

    def test_who_may_read_the_banks_words(self):
        number = self.came_back("BENE DECEASED")
        for name, reads in (("payments", True), ("headfinance", True), ("headcompliance", True), ("mlro", True), ("handler1", False), ("complaints", False), ("service", False)):
            page = words(self.get(name, f"/payments/{number}"))
            self.assertIn("Came back on 7 January 2027", page, name)
            self.assertEqual(["BENE DECEASED" in page, "may have died" in page, "Why it came back" in page], [reads] * 3, name)

    def test_a_death_that_only_the_ai_understands(self):
        self.core.approve("FW2001", pence(2500), [("teamleader", TL, "2027-01-04 13:20")])
        self.release(5)
        self.plan("A returned payment", day="2027-01-06", payment="P-0001", text="HOLDER NO LONGER LIVING")
        self.go("2027-01-07 08:05")
        self.assertEqual([task["team"] for task in self.core.tasks()], ["Payments"])
        self.tool.reader.model = ai.Model(Pretend({"kind": "Client may have died"}))
        self.tool.reader.work()
        self.assertEqual([(task["team"], task["message_to_client"]) for task in self.core.tasks()], [("Payments", ""), ("Client Care", "")])
        for name in ("service", "handler1", "complaints", "newbusiness"):
            page = words(self.get(name, "/payments/P-0001"))
            self.assertIn("Came back on 7 January 2027", page, name)
            self.assertNotRegex(page, "LIVING|died|Why it came back", name)

    def test_a_cancelled_payment_and_the_new_one(self):
        approval = [("teamleader", TL, "2027-01-04 13:20")]
        first = self.core.approve("FW2001", pence(2500), approval)
        self.go()
        self.core.cancel(first, self.now)
        second = self.core.approve("FW2001", pence(2400), approval)
        self.go()
        self.assertEqual([(self.payment(number)["state"] == p.CANCELLED, for_the_client(self.payment(number))) for number in (first, second)], [(True, None), (False, "Approved")])


if __name__ == "__main__":
    unittest.main()
