"""The practice sets of the Tests page, run by the tool's own code."""
import unittest

from helpers import PROJECT  # noqa: F401

from app import practice


class PracticeSetsTest(unittest.TestCase):
    def all_pass(self, results, count):
        wrong = [f"{row['item']}: expected {row['expected']!r}, but {row['actual']!r}" for row in results if not row["passed"]]
        self.assertEqual((len(results), wrong), (count, []), "\n".join(wrong))

    def test_the_27_payments(self):
        self.all_pass(practice.run_payments(), 27)

    def test_the_4_mornings(self):
        """31 bank lines, 1 missing line and 4 balances."""
        self.all_pass(practice.run_mornings(), 36)

    def test_the_18_sums_and_dates(self):
        self.all_pass(practice.run_sums(), 18)


if __name__ == "__main__":
    unittest.main()
