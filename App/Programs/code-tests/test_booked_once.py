"""Core admin's five reasons, and one bank line is booked at most once. Also when the tool is closed in the middle."""
import unittest
from html import unescape
from unittest import mock

from helpers import AppTest, words

from app import own
from app import payments as p
from app.alone import BOOKING
from app.core import CoreAdminAway
from app.lists import CannotRelease, fingerprint
from app.moneyin import ASK, BOOK_IT, NOT_OURS


class Closed(Exception):
    """The tool is closed at this moment."""


class Once(AppTest):
    def arrives(self, pounds, name, reference):
        self.plan("Money from a sender", day="2027-01-04", pounds=f"{pounds}", name=name, sort_code="ZZ-00-05", account_number="60000006", reference=reference)
        self.go("2027-01-05 08:05")
        return self.tool.matching.lines("name = ?", [name])[0]

    def booked(self):
        return [(row["client_id"], row["pence"]) for row in self.core.database.rows("SELECT * FROM money_in")]

    def closed_after_core_admin(self):
        """Core admin took the message, and the tool did not save it any more."""
        return mock.patch.object(self.tool.matching, "_result", side_effect=Closed)

    def choose(self, line, client, choice=BOOK_IT):
        self.tool.money_in.decide(line["line"], choice, client, "payments", own.PM, self.now)


class BookedOnceTest(Once):
    def test_the_click_is_finished_after_the_tool_was_closed(self):
        line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1O34 DEPOSIT")
        with self.closed_after_core_admin(), self.assertRaises(Closed):
            self.choose(line, "FW1034")
        self.assertEqual(self.booked(), [("FW1034", 400000)])
        self.open()
        for choice, client in ((BOOK_IT, "FW1019"), (NOT_OURS, "")):  # nobody can decide it a second time
            with self.assertRaises(own.NotAllowed):
                self.choose(line, client, choice)
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [("FW1034", 400000)])
        self.assertEqual(self.tool.matching.line(line["line"])["result"], "Booked by payments: FW1034")
        self.assertNotIn(line["line"], [row["line"] for _, row in self.tool.money_in.open_lines()])

    def test_the_same_message_books_once_and_another_client_is_refused(self):
        line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1O34 DEPOSIT")
        def send(client, amount):
            return self.core.money_in(line["line"], client, amount, line["day"], line["name"], self.now)
        self.assertEqual([send("FW1034", 400000).name, send("FW1034", 400000).name], ["fine", "fine"])
        for client, amount in (("FW1019", 400000), ("FW1034", 400001)):
            self.assertNotEqual(send(client, amount).name, "fine")
        self.assertEqual(self.booked(), [("FW1034", 400000)])
        with self.assertRaisesRegex(own.NotAllowed, "FW1034"):  # the page says who has it
            self.choose(line, "FW1019")
        self.choose(line, "FW1034")
        self.assertEqual(self.booked(), [("FW1034", 400000)])

    def test_money_that_was_booked_alone_does_not_count_twice_after_a_stop(self):
        """12,000 pounds twice would be more than the ISA can take in a year."""
        self.booked_alone_and_closed()
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [("FW1002", 1200000)])
        self.assertEqual(self.oduya()["result"], "Booked alone: FW1002")

    def booked_alone_and_closed(self):
        """12,000 pounds for an ISA. Core admin took the message, and the tool did not save it any more."""
        with mock.patch("app.matching.Matching._result", side_effect=Closed), self.assertRaises(Closed):
            self.arrives(12000, "D ODUYA", "FW1002 ISA")
        self.open()

    def oduya(self):
        return self.tool.matching.lines("name = 'D ODUYA' AND day = '2027-01-04'")[0]

    def test_a_booking_alone_is_finished_whatever_the_switches_say(self):
        self.booked_alone_and_closed()
        self.assertEqual(self.booked(), [("FW1002", 1200000)])
        self.tool.alone.turn(BOOKING, False, "payments", self.now)
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [("FW1002", 1200000)])
        self.assertEqual(self.oduya()["result"], "Booked alone: FW1002")
        with self.assertRaises(own.NotAllowed):
            self.choose(self.oduya(), "", NOT_OURS)
        self.assertEqual(self.tool.payments.all("kind = ?", [own.SENT_BACK]), [])
        self.assertEqual([row["item"] for row in self.tool.alone.all("job = 'PAY-1'")], [self.oduya()["line"]])

    def test_the_same_after_a_click(self):
        self.tool.alone.turn(BOOKING, False, "payments", self.now)
        self.arrives(12000, "D ODUYA", "FW1002 ISA")
        with self.closed_after_core_admin(), self.assertRaises(Closed):
            self.choose(self.oduya(), "FW1002")
        self.open()
        difference = self.tool.differences.get(self.oduya()["difference"])
        self.assertEqual(self.tool.money_in.choices(self.oduya(), difference), [])
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [("FW1002", 1200000)])
        self.assertEqual(self.oduya()["result"], "Booked by payments: FW1002")
        self.assertEqual(self.tool.payments.all("kind = ?", [own.SENT_BACK]), [])

    def test_a_booking_alone_that_core_admin_refuses_comes_to_a_person(self):
        """The tool is closed before core admin got the message, and the account is closed meanwhile."""
        with mock.patch("app.core.CoreAdmin.money_in", side_effect=Closed), self.assertRaises(Closed):
            self.arrives(12000, "D ODUYA", "FW1002 ISA")
        self.open()
        self.core.change_account("FW1002", status="Closed")
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [])
        difference, line = next((difference, line) for difference, line in self.tool.money_in.open_lines() if line["name"] == "D ODUYA")
        self.assertEqual(self.tool.money_in.choices(line, difference), [BOOK_IT, ASK, NOT_OURS])
        self.go("2027-01-05 08:10")
        self.assertEqual(len([line for _, line in self.tool.money_in.open_lines() if line["name"] == "D ODUYA"]), 1)

    def test_core_admin_checks_its_rules_again_when_it_books(self):
        """Its rules changed between the question and the message. The money waits for a person."""
        real = self.core.money_in
        def changed(*what):
            self.core.change_account("FW1002", status="Closed")
            return real(*what)
        with mock.patch.object(self.core, "money_in", changed):
            line = self.arrives(5000, "D ODUYA", "FW1002 ISA")
        self.assertEqual(self.booked(), [])
        self.assertIn(line["line"], [row["line"] for _, row in self.tool.money_in.open_lines()])

    def test_a_booking_waits_while_core_admin_is_away(self):
        line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1O34 DEPOSIT")
        payments = self.sign_in("payments")
        with mock.patch.object(self.core, "money_in", side_effect=CoreAdminAway):
            payments.post(f"/money-in/{line['line']}", data={"choice": BOOK_IT, "client": "FW1034"})
        page = payments.get("/money-in").text
        part = next(part for part in page.split('<section class="item">') if "4,000.00" in part)
        self.assertIn("The booking for FW1034 waits until policy admin has answered.", part)
        self.assertNotIn("<button", part)
        self.go("2027-01-05 08:06")
        self.assertEqual(self.booked(), [("FW1034", 400000)])

    def test_money_that_is_being_booked_is_not_sent_back(self):
        """The payment back was approved already. Then the client is found, and core admin's answer is lost until the list has closed."""
        line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1O34 DEPOSIT")
        self.choose(line, "", NOT_OURS)
        back = self.tool.payments.all("kind = ?", [own.SENT_BACK])[0]["number"]
        self.tool.own.approve(back, "payments", own.PM, self.now)
        self.go("2027-01-05 08:10")
        self.assertEqual(self.payment(back)["state"], p.READY)
        real = self.core.money_in
        def no_answer(*what):
            real(*what)
            raise CoreAdminAway
        with mock.patch.object(self.core, "money_in", no_answer):
            with self.assertRaises(CoreAdminAway):
                self.choose(line, "FW1034")
            self.go("2027-01-05 13:05")
        self.assertEqual(self.booked(), [("FW1034", 400000)])
        self.go("2027-01-05 13:06")
        self.assertEqual((self.payment(back)["state"], self.payment(back)["list"]), (p.CANCELLED, None))
        self.assertEqual(self.tool.matching.line(line["line"])["result"], "Booked by payments: FW1034")

    def test_with_no_open_account_another_client_can_be_chosen(self):
        self.core.change_account("FW1034", status="Closed")
        line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1034")
        difference = next(difference for difference, row in self.tool.money_in.open_lines() if row["line"] == line["line"])
        self.assertEqual(self.core.money_in_answer("FW1034", 400000, "2027-01-04").name, "no_open_account")
        self.assertEqual(self.core.money_in_answer("FW9999", 400000, "2027-01-04").name, "no_open_account")
        self.assertEqual(self.tool.money_in.choices(line, difference), [BOOK_IT, ASK, NOT_OURS])
        with self.assertRaisesRegex(own.NotAllowed, "FW1034"):
            self.choose(line, "FW1034")
        self.choose(line, "FW1019")
        self.assertEqual(self.booked(), [("FW1019", 400000)])

    def test_the_first_reason_counts_with_the_words_of_all(self):
        found = self.core.money_in_answer("FW1002", 10000, "2027-04-07")
        self.assertEqual(found.name, "below_smallest")
        self.assertIn("smallest payment of 500 pounds", found.words)
        self.assertIn("no limit for the tax year from 6 April 2027", found.words)


class FoundLaterTest(Once):
    """4,000 pounds arrive, and "Not ours" was chosen. Then the client is found."""
    def going_back(self):
        self.line = self.arrives(4000, "PELLWORTH INTERIORS LTD", "FW1O34 DEPOSIT")["line"]
        self.choose({"line": self.line}, "", NOT_OURS)
        self.approve_last()

    def backs(self):
        return self.tool.payments.all("kind = ? AND amount = 400000", [own.SENT_BACK])

    def approve_last(self):
        self.tool.own.approve(self.backs()[-1]["number"], "payments", own.PM, self.now)

    def release(self, day):
        self.go(f"2027-01-{day:02} 13:14")
        found = self.tool.lists.of_day(self.now.date())
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)

    def waiting(self):
        """{number of the bank line: what a person can choose}"""
        return {line["line"]: self.tool.money_in.choices(line, difference) for difference, line in self.tool.money_in.open_lines() if line["pence"] == 400000}

    def part(self):
        """The part of the page Money in about this money."""
        page = self.sign_in("payments").get("/money-in").text
        return next((part.split("</section>")[0] for part in page.split('<section class="item">') if "4,000.00" in part), "")

    def not_booked(self, choice, client=""):
        with self.assertRaises(own.NotAllowed):
            self.choose({"line": self.line}, client, choice)
        self.assertEqual(self.booked(), [])

    def test_the_list_is_closed_and_not_released(self):
        self.going_back()
        self.go("2027-01-05 13:05")
        self.assertEqual(self.backs()[0]["state"], p.IN_LIST)
        self.assertIn(BOOK_IT, self.part())
        self.choose({"line": self.line}, "FW1034")
        self.assertEqual(self.booked(), [("FW1034", 400000)])
        self.assertEqual((self.backs()[0]["state"], self.backs()[0]["list"]), (p.CANCELLED, None))
        self.assertEqual(self.tool.lists.on("L-270105"), [])

    def test_the_list_cannot_be_released_while_the_booking_waits(self):
        self.going_back()
        self.go("2027-01-05 13:05")
        with mock.patch.object(self.core, "money_in", side_effect=CoreAdminAway):
            with self.assertRaises(CoreAdminAway):
                self.choose({"line": self.line}, "FW1034")
            with self.assertRaises(CannotRelease):
                self.release(5)
        self.go("2027-01-05 13:15")
        self.assertEqual((self.booked(), self.backs()[0]["state"]), ([("FW1034", 400000)], p.CANCELLED))

    def test_the_bank_has_not_answered_and_then_it_is_sent(self):
        self.going_back()
        self.plan("No answer, but paid", payment=self.backs()[0]["number"])
        self.release(5)
        self.go("2027-01-05 13:16")
        self.assertEqual((self.backs()[0]["state"], self.waiting()), (p.NO_ANSWER, {self.line: []}))
        self.assertIn(f"This money is being sent back with {self.backs()[0]['number']}. Please wait for the bank's answer.", unescape(self.part()))
        self.assertNotIn("<button", self.part())
        for choice, client in ((BOOK_IT, "FW1034"), (ASK, "FW1034"), (NOT_OURS, "")):
            self.not_booked(choice, client)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.backs()[0]["state"], self.waiting(), self.part()), (p.SENT, {}, ""))
        self.not_booked(BOOK_IT, "FW1034")

    def refused(self):
        self.going_back()
        self.plan("Refuse", payment=self.backs()[0]["number"], text="ACCOUNT CLOSED")
        self.release(5)
        self.go("2027-01-05 13:16")

    def came_back(self):
        self.going_back()
        self.plan("A returned payment", day="2027-01-06", payment=self.backs()[0]["number"], text="ACCOUNT CLOSED")
        self.release(5)
        self.go("2027-01-07 08:05")

    def test_the_bank_refused_it(self):
        self.refused()
        self.assertEqual(self.waiting(), {self.line: [BOOK_IT, ASK, NOT_OURS]})
        self.assertIn("The bank refused F-", self.part())
        self.choose({"line": self.line}, "FW1034")
        self.assertEqual((self.booked(), self.waiting()), ([("FW1034", 400000)], {}))
        self.assertEqual([row["state"] for row in self.backs()], [p.REFUSED])
        self.go("2027-01-06 08:05")
        self.assertEqual(self.tool.balance.last()["gap"], 0)

    def test_it_came_back(self):
        self.came_back()
        returned = self.tool.matching.lines("day = '2027-01-06' AND pence = 400000")[0]
        difference = self.tool.differences.get(returned["difference"])
        self.assertEqual((difference["owner"], self.waiting()), ("Payments", {returned["line"]: [BOOK_IT, ASK, NOT_OURS]}))
        for text in ("arrived on 4 January 2027", "FW1O34 DEPOSIT", "came back on 7 January 2027"):
            self.assertIn(text, self.part())
        self.assertEqual(self.tool.balance.last()["gap"], 0)
        home = self.sign_in("payments").get("/").text
        self.assertEqual(words(home).count("4,000.00 pounds from PELLWORTH"), 1)
        self.assertNotIn(f"/differences/{difference['number']}", home)
        self.choose(returned, "FW1034")
        self.assertEqual((self.booked(), self.waiting()), ([("FW1034", 400000)], {}))
        row = self.core.database.rows("SELECT * FROM money_in")[0]
        self.assertEqual((row["line"], row["arrived"], row["sender"]), (returned["line"], "2027-01-04", "PELLWORTH INTERIORS LTD"))
        self.go("2027-01-08 08:05")
        self.assertEqual(self.tool.balance.last()["gap"], 0)

    def test_after_both_it_can_be_sent_back_again_after_a_click(self):
        for step in (self.refused, self.came_back):
            with self.subTest(step.__name__):
                self.setUp()
                step()
                self.go("2027-01-22 08:05")  # more than 10 working days later, and nothing goes by itself
                self.assertEqual(len(self.backs()), 1)
                self.choose({"line": next(iter(self.waiting()))}, "", NOT_OURS)
                first, second = self.backs()
                self.assertEqual((second["state"], second["account_number"]), (p.NEEDS_APPROVAL, first["account_number"]))
                self.assertNotEqual(first["number"], second["number"])
                self.assertEqual([choices for choices in self.waiting().values()], [[BOOK_IT, ASK]])
                self.approve_last()
                self.release(22)
                self.go("2027-01-25 08:05")
                self.assertEqual((self.backs()[-1]["state"], self.waiting(), self.booked()), (p.SENT, {}, []))
                self.assertEqual(self.tool.balance.last()["gap"], 0)

    def test_the_day_of_arrival_counts_when_it_came_back_twice(self):
        self.came_back()
        self.choose({"line": next(iter(self.waiting()))}, "", NOT_OURS)
        self.approve_last()
        self.plan("A returned payment", day="2027-01-08", payment=self.backs()[-1]["number"], text="ACCOUNT CLOSED")
        self.release(7)
        self.go("2027-01-11 08:05")
        self.choose({"line": next(iter(self.waiting()))}, "FW1034")
        self.assertEqual([row["arrived"] for row in self.core.database.rows("SELECT * FROM money_in")], ["2027-01-04"])


if __name__ == "__main__":
    unittest.main()
