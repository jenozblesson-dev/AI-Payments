"""The 7 payment checks."""
import unittest

from helpers import HEAD, PM, TL, ToolTest

from app import own
from app import payments as p
from app.pages import moment
from app.checks import DO_NOT_SEND, HOW, SEND


class ChecksTest(ToolTest):
    def state(self, number):
        return self.payment(number)["state"]

    def why(self, number):
        return self.payment(number)["why"]

    def test_a_good_payment_is_ready(self):
        number = self.approve("FW2001", 2500)
        self.go()
        self.assertEqual(self.state(number), p.READY)

    def test_the_stand_in_gives_the_fields_of_core_admin(self):
        """The fields that core admin gives."""
        self.approve("FW2001", 2500)
        self.assertEqual(set(self.core.ready_for_payments()[0]), {"number", "replaces", "kind", "request", "client_id", "account", "name", "sort_code", "full_number", "confirmed_on",
                                                                   "usable_from", "before_tax", "tax", "for_client", "same_day", "due", "approvals", "state", "made_at", "asked_on"})

    def test_an_approval_can_have_a_day_without_a_time(self):
        """The first approval of an old request comes from the old record, which knows only the day."""
        number = self.approve("FW2003", 30000, ("teamleader", TL, "2026-12-15"), ("payments", PM, "2027-01-04 10:00"), asked_on="2026-12-14")
        self.go()
        self.assertEqual((self.state(number), moment("2026-12-15")), (p.READY, "15 December 2026"))

    def test_check_1_a_number_is_taken_once_and_never_sent_again(self):
        number = self.approve("FW2001", 2500)
        lines = self.core.ready_for_payments
        self.core.ready_for_payments = lambda: lines() * 2
        self.go()
        self.go()
        self.assertEqual(len(self.tool.payments.all()), 1)
        self.assertEqual(len(self.tool.record.entries(number, "Ignored, this number was already here")), 1)

    def test_check_2_only_ready_goes_on(self):
        number = self.approve("FW1010", 2000)
        self.core.stop_client("FW1010")
        self.go()
        self.assertEqual((self.state(number), self.why(number)), (p.ON_HOLD, ""))
        self.core.stop_client("FW1010", False)
        self.go()
        self.assertEqual(self.state(number), p.READY)
        self.core.cancel(number, self.now)
        self.go()
        self.assertEqual(self.state(number), p.CANCELLED)

    def test_check_3_the_limit_counts_before_tax(self):
        one = self.approve("FW1009", 30000, tax="8503.87")
        same = self.approve("FW1031", 200000, ("payments", PM, "2027-01-04 09:00"), ("payments", PM, "2027-01-04 09:05"))
        both = self.approve("FW2003", 30000, ("headservice", HEAD, "2027-01-04 09:00"), ("payments", PM, "2027-01-04 09:05"))
        self.go()
        self.assertEqual((self.state(one), self.why(one)), (p.NEEDS, "The second approval is missing. It is given in core admin."))
        self.assertIn("Two different people", self.why(same))
        self.assertEqual(self.state(both), p.READY)

    def test_check_3_an_approval_counts_only_for_exactly_this_payment(self):
        number = self.approve("FW2001", 2500)
        self.go()
        self.core.change_line(number, amount=260000)
        self.go()
        self.assertEqual(self.state(number), p.NEEDS)
        self.assertIn("changed after the approval", self.why(number))

    def test_check_4_the_amount_in_the_money_book(self):
        number = self.approve("FW2002", 1500)
        self.core.change_line(number, amount=127500)
        self.go()
        self.assertIn('"Money going out" holds 1,500.00 pounds for it', self.why(number))

    def test_check_5_another_account_cannot_be_sent_or_overruled(self):
        number = self.approve("FW1021", 4000)
        self.core.change_line(number, account_number="10150416")
        self.go()
        self.assertEqual((self.state(number), self.why(number)), (p.NEEDS, "This is not the bank account that we confirmed for this client. The payment cannot be sent."))
        self.assertIsNone(self.tool.checks.open_question(self.payment(number), self.now.date()))
        with self.assertRaises(own.NotAllowed):
            self.tool.checks.decide(number, SEND, HOW[0], "payments", self.now)

    def test_check_5_a_new_account_waits_for_its_day(self):
        self.core.new_bank_account("FW1013", "Peter Wanjala", "ZZ-00-01", "10095028", "2027-01-04")
        number = self.approve("FW1013", 5000)
        self.go()
        self.assertEqual((self.state(number), self.payment(number)["waits_until"]), (p.WAITS, "2027-01-07"))
        self.go("2027-01-07 08:30")
        self.assertEqual(self.state(number), p.READY)

    def test_check_6_the_four_answers_of_the_bank(self):
        numbers = {client: self.approve(client, 1000) for client in ("FW2001", "FW1015", "FW1002", "FW1032")}
        self.go()
        self.assertEqual({client: self.state(number) for client, number in numbers.items()}, {"FW2001": p.READY, "FW1015": p.NEEDS, "FW1002": p.NEEDS, "FW1032": p.BACK})
        self.assertEqual([(task["team"], task["client_id"]) for task in self.core.tasks()], [("Customer Services", "FW1032")])

    def test_check_6_without_an_answer_the_payment_waits(self):
        number = self.approve("FW2001", 1000)
        self.go(bank_open=False)
        self.assertEqual((self.state(number), self.why(number)), (p.WAITS, "The bank has not answered the name check yet."))

    def test_check_7_the_same_amount_to_the_same_account(self):
        first, second = self.approve("FW2001", 2500), self.approve("FW2001", 2500, ("teamleader", TL, "2027-01-04 10:30"))
        self.go()
        self.assertEqual((self.state(first), self.state(second)), (p.READY, p.NEEDS))

    def test_check_7_one_large_amount_in_two_parts(self):
        numbers = [self.approve("FW1006", 15000), self.approve("FW1006", 12000)]
        self.go()
        for number in numbers:
            self.assertEqual(self.state(number), p.NEEDS)
            self.assertIn("27,000.00", self.why(number))

    def test_check_7_exactly_the_limit_together_is_fine(self):
        numbers = [self.approve("FW1006", 15000), self.approve("FW1006", 10000)]
        self.go()
        self.assertEqual([self.state(number) for number in numbers], [p.READY, p.READY])

    def test_check_7_one_account_of_two_clients(self):
        self.core.new_bank_account("FW1006", "Colin Strathdee", "ZZ-00-04", "10118785", "2026-12-01")
        number = self.approve("FW1017", 6000)
        self.go()
        self.assertEqual(self.state(number), p.NEEDS)
        self.assertIn("FW1006 and FW1017", self.why(number))

    def test_a_person_decides_with_fixed_choices(self):
        number = self.approve("FW1015", 3000)
        self.go()
        for choice, how in (("Yes", HOW[0]), (SEND, "I just know"), (SEND, "")):
            with self.assertRaises(own.NotAllowed):
                self.tool.checks.decide(number, choice, how, "payments", self.now)
        self.tool.checks.decide(number, SEND, "Only the spelling is different", "payments", self.now)
        self.go()
        self.assertEqual(self.state(number), p.READY)
        decision = self.tool.checks.decisions(number)[0]
        self.assertEqual((decision["how"], decision["by"], decision["at"]), ("Only the spelling is different", "payments", "2027-01-04 12:00"))

    def test_a_decision_counts_only_for_what_was_unusual_then(self):
        number = self.approve("FW1015", 3000)
        self.go()
        self.tool.checks.decide(number, SEND, HOW[2], "payments", self.now)
        self.approve("FW1015", 24000)
        self.go()
        self.assertEqual(self.state(number), p.NEEDS)

    def test_do_not_send(self):
        number = self.approve("FW1015", 3000)
        self.go()
        self.tool.checks.decide(number, DO_NOT_SEND, "", "payments", self.now)
        self.go()
        self.assertEqual(self.state(number), p.BACK)

    def test_a_decision_is_no_approval(self):
        number = self.approve("FW1015", 25001)
        self.go()
        self.assertIsNone(self.tool.checks.open_question(self.payment(number), self.now.date()))

    def test_compensation_follows_document_13(self):
        for complaint, pounds, roles, state in (("C1", 250, [TL], p.READY), ("C2", 251, [TL], p.NEEDS), ("C3", 2500, [HEAD], p.READY), ("C4", 2501, [HEAD], p.NEEDS),
                                                ("C5", 2501, [HEAD, "Head of Compliance"], p.READY)):
            self.tool.complaints.approve(complaint, "FW1001", pounds * 100, [(f"person {n}", role, "2027-01-04 10:00") for n, role in enumerate(roles)])
            self.go()
            found = self.tool.payments.all("item = ?", [complaint])[0]
            self.assertEqual((found["state"], found["from_account"]), (state, p.FERNHAVEN), complaint)

    def test_nobody_can_approve_a_withdrawal_here(self):
        number = self.approve("FW1022", "25000.01")
        self.go()
        for job in (PM, "Head of Finance"):
            with self.assertRaises(own.NotAllowed):
                self.tool.own.approve(number, "payments", job, self.now)


if __name__ == "__main__":
    unittest.main()
