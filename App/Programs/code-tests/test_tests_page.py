"""The Tests page, the practice sets and the clock of the test copy."""
import threading
import time
import unittest

from helpers import PagesTest, bank, words

from app.exact import money


class TestsPageTest(PagesTest):
    def test_only_the_payments_manager_opens_it(self):
        for name in ("headfinance", "headcompliance", "service", "admin"):
            self.assertIn(self.get(name, "/tests").status_code, (403, 404), name)

    def test_run_a_set_and_read_the_report(self):
        page = words(self.post("payments", "/tests/run", which="payments"))
        self.assertIn("27 of 27 right. Pass mark: 27 of 27", page)
        self.assertIn("No AI model", page)
        self.assertEqual(len(self.tool.payments.all()), 4)

    def test_without_the_tests_folder(self):
        from app import sets
        keep, sets.TESTS = sets.TESTS, sets.TESTS / "away"
        self.addCleanup(setattr, sets, "TESTS", keep)
        self.assertIn("The tests folder is not there.", words(self.post("payments", "/tests/run", which="sums")))

    def test_the_clock_moves_only_in_the_test_copy(self):
        self.post("payments", "/tests/new-copy")
        stop = threading.Event()

        def practice_bank():
            while not stop.is_set():
                if (self.copy.folder / "bank-exchange" / "to-bank" / "practice-time.txt").exists():
                    bank.Bank(self.copy.folder / "bank-exchange", self.place / "bank-data-of-the-copy").work()
                time.sleep(0.01)
        thread = threading.Thread(target=practice_bank)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(stop.set)
        self.copy.seconds = 5
        page = words(self.post("payments", "/tests/clock", to_day="2027-01-04", to_time="13:10"))
        self.assertIn("Test copy. Its clock says 4 January 2027 at 13:10", page)
        self.post("payments", "/lists/L-270104/release", seen=self.seen())
        self.post("payments", "/tests/clock", to_day="2027-01-05", to_time="08:30")
        self.assertEqual({row["state"] for row in self.copy.tool.payments.all("number LIKE 'P-%'")}, {"Sent"})
        self.assertEqual(self.now.day, 4)
        self.assertEqual({row["state"] for row in self.tool.payments.all()}, {"In today's list"})
        self.assertIn("Real data", words(self.post("payments", "/test-copy/leave")))
        self.assertIn("Choose a later time", words(self.post("payments", "/tests/clock", to_day="2027-01-05", to_time="08:00")))
        self.assertIn("Choose a later time", words(self.post("payments", "/tests/clock", to_day="2027-03-01", to_time="08:00")))

    def test_a_closed_bank_is_named(self):
        self.post("payments", "/tests/new-copy")
        self.assertIn("The practice bank is not open", words(self.post("payments", "/tests/clock", to_day="2027-01-04", to_time="13:10")))

    def test_a_planned_mistake_is_a_file_for_the_bank(self):
        self.post("payments", "/tests/new-copy")
        self.assertIn("starts with ZZ", words(self.post("payments", "/tests/plan", mistake="Another account", payment="P-0001", sort_code="12-34-56")))
        self.assertIn("Planned: A charge.", words(self.post("payments", "/tests/plan", mistake="A charge", on_day="2027-01-05", pounds="12.50")))
        self.assertEqual(len(list(self.copy.tool.exchange.to.glob("plan-*.csv"))), 1)
        self.assertEqual(money(1250), "12.50")



if __name__ == "__main__":
    unittest.main()
