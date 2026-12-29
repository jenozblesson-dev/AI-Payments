"""The tool stops itself, payments come back, second checks and switches. And what happens when the bank or its file is silent."""
import unittest

from week import WeekTest

from app import differences as d
from app import own
from app import payments as p
from app.alone import BOOK, BOOKING, MISTAKES, NEEDED, READING, STOP, WHY_ON, NotPossible
from app.differences import AGAIN, FERNHAVEN_FIRST, NEW_LIST, REST, STAYS
from app.exact import pence
from app.lists import CHECKS, CannotRelease, fingerprint
from app.own import NotThisPerson
from app.rules import VERSION
from app.stops import WHAT_WAS_DONE


class StopTest(WeekTest):
    DAYS = []

    def one_payment(self, client="FW2001", pounds=2500):
        number = self.approve(client, pounds)
        self.go()
        return number

    def kinds(self):
        return sorted(row["kind"] for row in self.tool.differences.open_ones() if row["kind"] != d.UNKNOWN)

    def one(self, kind):
        return self.tool.differences.all("kind = ?", [kind])[0]

    def can_release(self):
        found = {"number": "x", "day": f"{self.now.date()}"}
        return dict((name, right) for name, right, _ in self.tool.lists.release_checks(found, self.now, []))[CHECKS[3]]

    def start_again(self):
        self.tool.stops.start_again(self.now, "payments", own.PM, WHAT_WAS_DONE[0])
        self.assertTrue(self.tool.stops.now())
        self.tool.stops.start_again(self.now, "headfinance", own.HF, WHAT_WAS_DONE[0])
        self.assertIsNone(self.tool.stops.now())

    def test_kind_2(self):
        self.plan("A payment of its own", day="2027-01-04", pounds="750.00", name="J SMITH", sort_code="ZZ-00-05", account_number="60000007", reference="ONLINE TRF")
        self.go("2027-01-05 08:00")
        self.assertEqual((self.kinds(), self.can_release()), ([2], False))
        self.assertIn("750.00 pounds left the bank, and we did not send them.", self.tool.stops.now()["reasons"])
        self.assertEqual(len(self.tool.alone.all("job = ?", [STOP])), 1)
        self.start_again()
        self.assertTrue(self.can_release())

    def test_a_top_up_goes_while_all_is_stopped(self):
        self.test_kind_2_only_stop()
        top_up = self.tool.payments.all("kind = ?", [own.TOP_UP])[0]
        with self.assertRaises(CannotRelease):
            self.tool.lists.release_top_up(top_up["number"], "headfinance", own.HF, self.now)
        self.tool.own.approve(top_up["number"], "headfinance", own.HF, self.now)
        self.go()
        with self.assertRaises(NotThisPerson):
            self.tool.lists.release_top_up(top_up["number"], "payments", own.PM, self.now)
        self.tool.lists.release_top_up(top_up["number"], "headfinance", own.HF, self.now)
        self.go("2027-01-06 08:05")
        self.assertEqual(self.payment(top_up["number"])["state"], p.SENT)
        self.assertTrue(self.tool.stops.now())
        self.assertEqual((self.tool.balance.last()["gap"], self.tool.balance.top_up_there("2027-01-05")), (-75000, 75000))
        two = self.one(2)
        self.assertEqual(list(self.tool.differences.choices(two, own.HF, self.now.date())), [STAYS])
        self.assertEqual(self.tool.differences.choices(two, own.PM, self.now.date()), {})
        self.tool.differences.decide(two["number"], STAYS, "headfinance", own.HF, self.now)
        self.go("2027-01-07 08:05")
        self.assertEqual((self.tool.balance.last()["gap"], self.kinds()), (0, []))
        self.assertEqual(self.tool.payments.all("kind = ?", [own.TAKE_BACK]), [])

    def test_kind_2_only_stop(self):
        self.plan("A payment of its own", day="2027-01-04", pounds="750.00", name="J SMITH", sort_code="ZZ-00-05", account_number="60000007", reference="ONLINE TRF")
        self.go("2027-01-05 08:05")
        self.assertTrue(self.tool.stops.now())

    def test_kind_2_is_put_right(self):
        self.test_kind_2_only_stop()
        self.plan("Money from a sender", day="2027-01-05", pounds="750.00", name="J SMITH", sort_code="ZZ-00-05", account_number="60000007", reference="RETURNED")
        self.go("2027-01-06 08:05")
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"]), ([], 0))
        self.assertEqual({row["state"] for row in self.tool.payments.all("kind = ?", [own.TOP_UP])}, {p.CANCELLED})

    def test_kind_4_and_the_money_comes_back(self):
        number = self.one_payment()
        self.plan("Another account", payment=number, sort_code="ZZ-00-02", account_number="10261372")
        self.release(4)
        self.go("2027-01-05 08:05")
        self.assertEqual((self.kinds(), self.can_release()), ([4], False))
        self.assertIn("2,500.00 pounds for FW2001 went to another account.", self.tool.stops.now()["reasons"])
        self.plan("Money from a sender", day="2027-01-05", pounds="2500.00", name="Priya Nambiar", sort_code="ZZ-00-02", account_number="10261372", reference=f"FERNHAVEN {number}")
        self.go("2027-01-06 08:05")
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"]), ([4], pence(2500)))
        self.tool.differences.decide(self.one(4)["number"], AGAIN, "payments", own.PM, self.now)
        self.go("2027-01-07 08:05")
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"], self.core.pots("2027-01-06")["going_out"]), ([], 0, pence(5600)))

    def test_kind_4_and_fernhaven_pays_first(self):
        number = self.one_payment()
        self.plan("Another account", payment=number, sort_code="ZZ-00-02", account_number="10261372")
        self.release(4)
        self.go("2027-01-12 08:05")
        self.assertEqual(self.tool.differences.choices(self.one(4), own.HF, self.now.date()), {})
        self.go("2027-01-13 08:05")
        self.assertEqual([row["number"] for row in self.tool.differences.old(self.now.date())][-1], self.one(4)["number"])
        self.tool.differences.decide(self.one(4)["number"], FERNHAVEN_FIRST, "headfinance", own.HF, self.now)
        self.assertEqual(self.tool.payments.all("kind = ?", [own.TOP_UP])[0]["amount"], pence(2500))
        self.go("2027-01-14 08:05")
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"]), ([4], -pence(2500)))

    def test_kind_3_core_admin_pays_the_rest(self):
        number = self.one_payment()
        self.plan("Another amount", payment=number, pounds="2400.00")
        self.release(4)
        self.go("2027-01-05 08:05")
        self.tool.differences.decide(self.one(3)["number"], REST, "payments", own.PM, self.now)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"]), ([], 0))
        self.assertIn("100.00 pounds", self.core.tasks()[-1]["text"])

    def test_kind_11(self):
        self.one_payment()
        self.release(4)
        self.go("2027-01-05 08:05")
        self.assertEqual(self.kinds(), [])
        with self.tool.database.change() as db:
            db.execute("DELETE FROM bank_lines WHERE payment = 'P-0001'")
        self.tool.balance.work_out(self.tool.matching.last_matched(), self.now)
        self.assertEqual((self.kinds(), self.can_release()), ([11], False))

    # The silent bank

    def test_no_answer_but_paid(self):
        number = self.one_payment()
        self.plan("No answer, but paid", payment=number)
        self.release(4)
        self.go("2027-01-04 14:00")
        self.assertEqual((self.payment(number)["state"], len(self.tool.lists.without_answer(self.now))), (p.NO_ANSWER, 1))
        self.go("2027-01-05 08:05")
        self.assertEqual((self.payment(number)["state"], self.payment(number)["sent_on"]), (p.SENT, "2027-01-04"))
        self.assertEqual((self.kinds(), self.tool.balance.last()["gap"]), ([], 0))
        self.assertEqual(len(list(self.tool.exchange.to.glob("list-*"))), 1)

    def test_no_answer_and_not_paid(self):
        number = self.one_payment()
        self.plan("No answer, not paid", payment=number)
        self.release(4)
        self.go("2027-01-05 08:05")
        self.assertEqual((self.payment(number)["state"], self.kinds(), self.tool.balance.last()["gap"]), (p.NO_ANSWER, [1], 0))
        self.assertEqual(self.tool.differences.choices(self.one(1), own.PM, self.now.date()), {})
        self.go("2027-01-06 08:05")
        self.tool.differences.decide(self.one(1)["number"], NEW_LIST, "payments", own.PM, self.now)
        self.release(6)
        self.go("2027-01-07 08:05")
        self.assertEqual((self.payment(number)["state"], self.kinds(), self.tool.balance.last()["gap"]), (p.SENT, [], 0))

    def test_no_file(self):
        self.plan("No file", day="2027-01-04")
        self.one_payment()
        self.release(4)
        self.approve("FW1022", 9000, ("teamleader", "Customer Services team leader", "2027-01-05 09:00"))
        self.go("2027-01-05 13:10")
        self.assertEqual([f"{day}" for day in self.tool.matching.missing_files(self.now.date())], ["2027-01-04"])
        rows = self.tool.lists.on("L-270105")
        with self.assertRaisesRegex(CannotRelease, "The bank's file for 4 January 2027 is not here. You can release today's list once without it."):
            self.tool.lists.release("L-270105", fingerprint(rows), "payments", own.PM, self.now)
        self.tool.lists.release("L-270105", fingerprint(rows), "payments", own.PM, self.now, without_file=True)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.tool.matching.missing_files(self.now.date()), self.kinds(), self.tool.balance.last()["gap"]), ([], [], 0))

    def test_two_days_without_a_file(self):
        self.plan("No file", day="2027-01-04")
        self.plan("No file", day="2027-01-05")
        self.go("2027-01-06 09:00")
        self.approve("FW1022", 9000, ("teamleader", "Customer Services team leader", "2027-01-06 09:00"))
        self.go("2027-01-06 13:10")
        with self.assertRaises(CannotRelease):
            self.tool.lists.release("L-270106", fingerprint(self.tool.lists.on("L-270106")), "payments", own.PM, self.now, without_file=True)

    # Payments that come back

    def test_two_reasons(self):
        first, second = self.one_payment(), self.one_payment("FW1022", 9000)
        for number, text in ((first, "ACCOUNT CLOSED"), (second, "BENE DECEASED")):
            self.plan("A returned payment", day="2027-01-05", payment=number, text=text)
        self.release(4)
        self.go("2027-01-06 08:05")
        self.assertEqual({self.core.payment(number)["state"] for number in (first, second)}, {"Came back"})
        tasks = {task["payment"]: task for task in self.core.tasks() if task["payment"]}
        self.assertEqual((tasks[second]["team"], tasks[second]["message_to_client"]), ("Client Care", ""))
        self.assertEqual((tasks[first]["team"], self.payment(first)["return_kind"]), ("Payments", "Not said"))
        self.tool.returns.choose(first, "Account closed", "payments", own.PM, self.now)
        self.assertEqual(self.core.tasks()[-1]["team"], "Customer Services")
        with self.assertRaises(own.NotAllowed):
            self.tool.returns.choose(second, "Account closed", "payments", own.PM, self.now)
        self.go("2027-01-07 08:05")
        self.assertEqual((self.tool.balance.last()["gap"], self.kinds()), (0, []))

    # Second checks and switches

    def six_lines(self):
        for n in range(6):
            self.plan("Money from a sender", day="2027-01-04", pounds=f"{600 + n}.00", name="D ODUYA", sort_code="ZZ-00-05", account_number="60000002", reference="FW1002")
        self.go("2027-01-05 08:05")
        return sorted(self.tool.alone.all("job = ?", [BOOK]), key=lambda row: row["number"])

    def test_every_fifth_line(self):
        self.assertEqual([row["second_check"] == NEEDED for row in self.six_lines()], [True, False, False, False, False, True])

    def test_a_wrong_line_needs_its_kind(self):
        rows = self.six_lines()
        for row in rows:
            self.assertEqual((row["job"], row["made_by"], row["rules"], row["how"]), ("PAY-1", "Fixed rule", VERSION, "Alone"))
        self.assertEqual([row["number"] for row in reversed(self.tool.alone.all())], list(range(1, len(self.tool.alone.all()) + 1)))
        with self.assertRaises(NotPossible):
            self.tool.alone.second_check(rows[0]["number"], "Wrong", "", "payments", self.now)
        self.assertEqual(len(self.tool.alone.second_checks_open()), 2)
        self.tool.alone.second_check(rows[0]["number"], "Wrong", MISTAKES[0], "payments", self.now)
        with self.assertRaises(NotPossible):
            self.tool.alone.second_check(rows[0]["number"], "Right", "", "payments", self.now)

    def test_the_switches(self):
        alone = self.tool.alone
        alone.turn(BOOKING, False, "payments", self.now)
        self.assertEqual((alone.may(BOOK), alone.may(STOP), alone.is_on(READING)), (False, True, True))
        with self.assertRaises(NotPossible):
            alone.turn(BOOKING, True, "payments", self.now)
        alone.turn(BOOKING, True, "payments", self.now, WHY_ON[2])
        self.assertEqual([(row["state"], row["by"], row["reason"]) for row in alone.uses()], [("On", "payments", WHY_ON[2]), ("Off", "payments", "")])
        self.assertEqual(len(self.tool.record.entries(what="Booking alone: switched off") + self.tool.record.entries(what="Booking alone: switched on")), 2)

    def test_the_list_is_a_suggestion(self):
        """The tool prepares the list, and the release is the decision."""
        self.one_payment()
        self.release(4)
        row = self.tool.alone.all("job = 'PAY-3'")[0]
        self.assertEqual((row["how"], row["made_by"], row["item"], row["decision"], row["decided_by"]), ("Suggested", "Both", "L-270104", "Taken", "payments"))


if __name__ == "__main__":
    unittest.main()
