"""The list of bank holidays, its end, and the question of each morning after it."""
import unittest
from datetime import date
from unittest import mock

from helpers import TL, AppTest, words

import bank  # isort: skip
from app import own, rules, sums
from app import payments as p
from app.dates import LISTED, NotKnownYet, is_working_day
from app.lists import fingerprint
from app.texts import say

QUESTION = "The list of bank holidays has ended. Is today a working day for banks?"
PAGES = ("/", "/lists", "/payments", "/matching", "/money-in", "/own-payments", "/done", "/tests")


def end_list(test, after):
    """Only for this test, the list has no days from this day on."""
    rule = rules.RULES["bank_holidays_england"]
    test.addCleanup(rule.__setitem__, "values", rule["values"])
    rule["values"] = [entry for entry in rule["values"] if (entry["from"] or "") < after] + [{"from": after, "value": None}]


class ListTest(unittest.TestCase):
    def test_the_list_goes_on_until_the_end_of_2029(self):
        found = [day for entry in rules.RULES["bank_holidays_england"]["values"] for day in entry["value"] or []]
        self.assertEqual([day for day in found if day[:4] == "2028"], ["2028-01-03", "2028-04-14", "2028-04-17", "2028-05-01", "2028-05-29", "2028-08-28", "2028-12-25", "2028-12-26"])
        self.assertEqual([day for day in found if day[:4] == "2029"], ["2029-01-01", "2029-03-30", "2029-04-02", "2029-05-07", "2029-05-28", "2029-08-27", "2029-12-25", "2029-12-26"])
        self.assertEqual({day for day in found if day >= "2027"}, bank.HOLIDAYS)  # the practice bank shares no code, and has its own list
        self.assertTrue(all(date.fromisoformat(day).weekday() < 5 for day in found))
        self.assertEqual(LISTED.ends(date(2027, 1, 4)), date(2029, 12, 31))

    def test_after_the_end_it_is_not_known(self):
        self.assertTrue(is_working_day(date(2029, 12, 31)))
        self.assertFalse(is_working_day(date(2030, 1, 5)))  # a Saturday
        for unknown in (date(2030, 1, 1), date(2030, 1, 2)):
            with self.assertRaises(NotKnownYet):
                is_working_day(unknown)
        self.assertIsNone(sums.tax_due(date(2030, 1, 5)))
        self.assertIsNone(sums.send_back_on(date(2029, 12, 28)))


class EndOfTheListTest(AppTest):
    def pages(self, *names):
        """Every page of these people opens. Gives the words of each one."""
        found = {}
        for name in names:
            browser = self.sign_in(name)
            for address in PAGES:
                answer = browser.get(address)
                self.assertIn(answer.status_code, (200, 404), f"{name}, {address}")
                found[name, address] = words(answer)
        return found

    def approve_on(self, client, day):
        return self.approve(client, 1000, ("teamleader", TL, f"2027-02-{day:02} 10:00"))

    def answer(self, name, words_of_the_button):
        return self.sign_in(name).post("/working-day", data={"answer": words_of_the_button})

    def matched(self):
        return f"{self.tool.matching.last_matched()}"

    def test_the_payments_manager_is_told_before_the_end(self):
        end_list(self, "2027-08-01")
        line = "The list of bank holidays ends on 31 July 2027 Please have the next year added from GOV.UK."
        self.go("2027-01-29 09:00")
        self.assertNotIn(line, words(self.sign_in("payments").get("/")))
        self.go("2027-02-01 09:00")
        self.assertIn(line, words(self.sign_in("payments").get("/")))
        self.assertNotIn(line, words(self.sign_in("headfinance").get("/")))
        self.assertNotIn(QUESTION, words(self.sign_in("payments").get("/")))
        self.assertIn(say("not_here", self.now), words(self.answer("payments", "Yes")))  # nobody can answer what the list knows

    def test_a_person_says_each_day_if_banks_work(self):
        end_list(self, "2027-02-01")
        self.enterContext(mock.patch.object(bank, "HOLIDAYS", bank.HOLIDAYS | {"2027-02-02"}))
        self.go("2027-01-29 09:00")
        self.go("2027-02-01 08:05")
        self.assertEqual(self.matched(), "2027-01-29")
        first = self.approve_on("FW2001", 1)
        self.go("2027-02-01 13:25")
        self.assertEqual(self.payment(first)["state"], p.READY)
        self.assertIsNone(self.tool.lists.of_day(self.now.date()))
        found = self.pages("payments", "headfinance", "clientcare", "service", "handler1", "headcompliance")
        for name in ("payments", "headfinance"):
            self.assertIn(QUESTION, found[name, "/"])
        self.assertNotIn(QUESTION, found["headcompliance", "/"])
        self.assertIn(say("list_waits_for_the_day", self.now), found["payments", "/lists"])
        self.assertIn(say("hmrc_day_not_known", self.now), found["payments", "/own-payments"])
        self.assertIn(self.answer("headcompliance", "Yes").status_code, (403, 404))

        self.go("2027-02-01 13:30")
        self.answer("payments", "Yes")
        self.go("2027-02-01 13:31")
        self.assertEqual([row["number"] for row in self.tool.lists.on("L-270201")], [first])
        self.assertNotIn(QUESTION, words(self.sign_in("headfinance").get("/")))
        self.assertEqual([(row["who"], row["item"]) for row in self.tool.record.entries(what="Working day for banks: Yes")], [("payments", "2027-02-01")])

        self.go("2027-02-02 08:05")
        self.answer("headfinance", "No")
        self.assertIn(say("already_done", self.now), words(self.answer("payments", "Yes")))
        second = self.approve_on("FW1022", 2)
        self.go("2027-02-02 16:00")
        self.assertIsNone(self.tool.lists.of_day(self.now.date()))
        self.assertEqual([self.payment(number)["state"] for number in (first, second)], [p.READY, p.READY])
        self.assertIn(say("no_working_day", self.now), self.pages("payments", "headfinance")["payments", "/lists"])

        self.go("2027-02-03 08:05")
        self.assertEqual(self.matched(), "2027-02-01")  # the bank was closed on Tuesday, so its file came today
        self.answer("payments", "Yes")
        self.go("2027-02-03 13:14")
        found = self.tool.lists.of_day(self.now.date())
        self.assertEqual((found["closed_at"], [row["number"] for row in self.tool.lists.on(found["number"])]), ("2027-02-03 13:00", [first, second]))
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)
        self.go("2027-02-04 08:05")
        self.assertEqual([self.payment(number)["state"] for number in (first, second)], [p.SENT, p.SENT])
        self.assertEqual(self.matched(), "2027-02-03")
        self.pages("payments", "headfinance", "headcompliance")

    def test_a_day_without_any_answer_holds_nothing_up_later(self):
        """Nobody answered on Monday. The bank worked, so its file is matched on Tuesday."""
        end_list(self, "2027-02-01")
        waiting = self.approve_on("FW2001", 1)
        self.go("2027-02-02 08:05")
        self.assertEqual(self.matched(), "2027-02-01")
        self.assertIsNone(self.tool.lists.get("L-270201"))
        self.answer("payments", "Yes")
        self.go("2027-02-02 13:05")
        self.assertEqual([row["number"] for row in self.tool.lists.on("L-270202")], [waiting])
        self.assertIsNone(self.tool.lists.get("L-270201"))
        self.pages("payments", "headfinance", "headcompliance")

    def test_the_file_of_the_bank_counts_more_than_a_wrong_no(self):
        end_list(self, "2027-02-01")
        self.go("2027-02-01 08:05")
        self.answer("payments", "No")
        self.go("2027-02-02 08:05")
        self.assertEqual(self.matched(), "2027-02-01")
        self.go("2027-02-03 08:05")
        self.assertEqual(self.matched(), "2027-02-02")

    def test_a_day_to_come_is_not_known_yet(self):
        """A payment of Friday is not in the bank's file, and money was booked alone. Both need a day of this week."""
        number = self.approve("FW2001", 1000, ("teamleader", TL, "2027-01-29 10:00"))
        self.plan("Money from a sender", day="2027-01-29", pounds="1500.00", name="V DRESSEN", sort_code="ZZ-00-05", account_number="60000008", reference="FW1006")
        self.plan("A line too few", payment=number)
        end_list(self, "2027-02-01")
        self.go("2027-01-29 13:14")
        found = self.tool.lists.of_day(self.now.date())
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)
        self.go("2027-02-01 08:05")
        difference = self.tool.differences.open_ones(payment=number)[0]
        self.assertIsNone(difference["due"])
        found = self.pages("payments", "headfinance")
        self.assertIn("not known yet", found["payments", "/matching"])
        self.assertIn("Until not known yet.", found["payments", "/done"])
        self.assertIn("not known yet", words(self.sign_in("payments").get(f"/differences/{difference['number']}")))
        self.answer("payments", "Yes")
        self.go("2027-02-02 08:05")
        self.answer("payments", "Yes")
        self.go("2027-02-03 08:05")
        self.answer("payments", "Yes")
        self.assertEqual([row["due"] for row in self.tool.differences.all("payment = ?", [number])], ["2027-02-02"])
        self.assertIn("3 February 2027", words(self.sign_in("payments").get("/done")))

    def test_a_new_test_copy_asks_again(self):
        end_list(self, "2027-02-01")
        for answer in ("No", "Yes"):
            self.copy.make_new()
            self.copy.move(self.now.replace(month=2, day=1, hour=9))
            days = self.copy.tool.days
            self.assertTrue(days.question())
            days.answer(answer, "payments", own.PM, self.copy.clock())
            self.assertEqual(days.is_working_day(date(2027, 2, 1)), answer == "Yes")
        self.assertFalse(self.tool.days.question())  # the real data is still on 4 January


if __name__ == "__main__":
    unittest.main()
