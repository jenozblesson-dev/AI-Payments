"""The link to policy admin: the same days as with the stand-in, but through a real address on this computer. And what happens when policy admin does not answer."""
import os
import unittest
from unittest import mock

from admin_door import KEY, AdminDoor
from helpers import ToolTest
from week import WeekTest

from app import core_link, joinings, needs_you
from app.complaints import ComplaintsAgent
from app.core import CoreAdmin, CoreAdminAway
from app.core_link import JoinedCore
from app.lists import fingerprint
from app.tool import Tool


class Desk:
    def __init__(self, tool, now):
        self.tool, self.now, self.today = tool, now, now.date()


class LinkTest(ToolTest):
    def open(self):
        self.core = CoreAdmin(self.folder / "core-admin-stand-in.sqlite", days=self.DAYS)
        self.door = AdminDoor(self.core)
        self.addCleanup(self.door.close)
        self.link = JoinedCore(self.folder / "link.sqlite", self.door.address, KEY, keep=0)
        self.tool = Tool(self.folder, clock=self.clock, core_admin=self.link, complaints=ComplaintsAgent(self.folder / "complaints-stand-in.sqlite", days=self.DAYS))

    def clock(self):
        self.core.play(self.now)  # policy admin has its own clock and its own people
        return self.now


class WeekThroughTheLinkTest(LinkTest, WeekTest):
    DAYS = None

    def test_the_practice_days_end_the_same_as_with_the_stand_in(self):
        self.week(7)
        through = self.state()
        direct = WeekTest("run")
        direct.setUp()
        self.addCleanup(direct.doCleanups)
        direct.week(7)
        self.assertEqual(through, self.state_of(direct.tool, direct.core))
        self.assertEqual({row["state"] for row in self.core.ask("SELECT state FROM ready")}, {"Sent", "Came back"})

    def state(self):
        return self.state_of(self.tool, self.core)

    def state_of(self, tool, core):
        return {"payments": [(row["number"], row["state"], row["amount"], row["sent_on"]) for row in tool.payments.all()], "differences": [(row["number"], row["kind"], row["effect"], row["closed"]) for row in tool.database.rows("SELECT * FROM differences")],
                "balance": tool.balance.last("Clients' money")["gap"], "pots": core.pots("2027-01-07"), "money in": core.ask("SELECT line, client_id, pence FROM money_in ORDER BY line"),
                "tasks": sorted((row["team"], row["client_id"] or "", row["text"]) for row in core.tasks())}


class OneQuestionTest(LinkTest):
    def test_it_answers_like_the_stand_in(self):
        self.approve("FW1004", "3000")
        for ask in (lambda core: core.client("FW1002"), lambda core: core.client("FW9999"), lambda core: core.names_of("FW1018"), lambda core: core.people("FW1024"), lambda core: core.bank_account("FW1002"),
                    lambda core: core.held_for("P-0001"), lambda core: core.pots("2026-12-31"), lambda core: core.fund_net("2027-01-04"), lambda core: core.sending_stopped(), lambda core: core.book_is_right(),
                    lambda core: core.money_in_answer("FW1002", 500000, "2027-01-04", "BL-1"), lambda core: core.money_in_answer("FW9999", 100, "2027-01-04")):
            theirs, ours = ask(self.core), ask(self.link)
            self.assertEqual({name: value for name, value in theirs.items() if name in ours} if isinstance(theirs, dict) else theirs, ours)
        bank = self.core.bank_account("FW1002")
        self.assertEqual(self.link.holders(bank["sort_code"], bank["account_number"]), ["FW1002"])
        self.assertEqual(self.link.account("FW1002")["product"], self.core.account("FW1002")["product"])

    def test_nothing_is_sent_while_policy_admin_does_not_answer(self):
        self.approve("FW1004", "3000")
        self.go("2027-01-04 13:05")
        self.door.silent = True
        found = self.tool.lists.of_day(self.now.date())
        with self.assertRaises(CoreAdminAway):
            self.link.sending_stopped()
        with self.assertRaises(Exception):
            self.tool.lists.release(found["number"], "x", "payments", "Payments Manager", self.now)
        self.assertEqual(self.tool.payments.all("state = 'Sent'"), [])

    def test_what_happened_waits_until_policy_admin_answers_and_is_told_once(self):
        number = self.approve("FW1004", "3000")
        self.door.silent = True
        for _ in range(2):
            self.link.sent(number, self.now)
        with self.assertRaises(CoreAdminAway):
            self.link.pots("2027-01-04")  # the book there does not know it yet, so its balance is not the right one
        self.door.silent = False
        self.assertEqual(self.link.pots("2027-01-04")["going_out"], self.core.pots("2027-01-04")["going_out"])
        self.assertEqual((self.core.payment(number)["state"], list(self.door.told)), ("Sent", [f"sent {number}"]))

    def released(self, *lost):
        """The list of Monday with two payments, released while policy admin has just cancelled the ones in lost."""
        numbers = [self.approve("FW1004", "3000"), self.approve("FW1009", "2000")]
        self.go("2027-01-04 13:05")
        self.door.cancelled = {numbers[place] for place in lost}
        found = self.tool.lists.of_day(self.now.date())
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", "Payments Manager", self.now)
        self.go("2027-01-04 13:10")
        return [self.payment(number)["state"] for number in numbers]

    def test_policy_admin_knows_a_payment_is_on_its_way_before_the_bank_does(self):
        self.assertEqual(self.released(), ["Sent", "Sent"])
        self.assertEqual([name.split()[0] for name in self.door.told], ["released", "released", "sent", "sent"])

    def test_a_payment_that_was_cancelled_at_the_last_moment_is_not_sent(self):
        first, second = self.released(0)
        self.assertNotEqual(first, "Sent")
        self.assertEqual(second, "Sent")
        self.assertEqual(self.link.not_taken(), [])  # nothing left the bank, so nobody has to do anything

    def test_a_payment_that_was_stopped_at_the_last_moment_can_go_later(self):
        """Policy admin says no while its emergency switch is off. The next try is a new question."""
        number = self.approve("FW1004", "3000")
        self.door.cancelled = {number}
        self.assertFalse(self.link.released(number, self.now))
        self.door.cancelled = set()
        self.assertEqual([self.link.released(number, self.now) for _ in range(2)], [True, True])
        self.assertEqual(len(self.door.told), 1)

    def test_what_policy_admin_does_not_take_is_shown_and_not_repeated(self):
        number = self.approve("FW1004", "3000")
        self.door.cancelled = {number}
        self.link.sent(number, self.now)
        self.link.clients()
        self.assertEqual((self.link.not_taken(), self.door.told), (["This payment was cancelled here."], {}))
        self.link.sent(number, self.now)
        self.assertEqual(len(self.link.not_taken()), 1)
        self.assertIn("Core admin did not take something that this tool told it: This payment was cancelled here.", needs_you.messages(Desk(self.tool, self.now)))

    def test_an_answer_that_is_not_as_agreed_counts_as_none(self):
        self.approve("FW1004", "3000")
        wrong = (lambda found: [], lambda found: found | {"sending_stopped": "no"}, lambda found: found | {"payments": [row | {"tax": "ten"} for row in found["payments"]]}, lambda found: found | {"clients": None})
        for change in wrong:
            self.door.change = lambda path, found, change=change: change(found)
            with self.subTest(change), self.assertRaises(CoreAdminAway):
                self.link.ready_for_payments()

    def test_without_the_right_key_there_is_no_answer(self):
        for key in ("", "another-key-that-is-long-enough"):
            with self.assertRaises(CoreAdminAway):
                JoinedCore(self.folder / f"other{len(key)}.sqlite", self.door.address, key).clients()

    def test_the_key_leaves_the_environment(self):
        with mock.patch.dict(os.environ, {core_link.KEY: KEY}):
            self.assertIsInstance(joinings.LINKS["core_admin"](self.folder), JoinedCore)
            self.assertNotIn(core_link.KEY, os.environ)


if __name__ == "__main__":
    unittest.main()
