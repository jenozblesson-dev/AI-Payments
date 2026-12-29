"""The practice bank takes a file, answers it, and writes its file of the day. It makes only the mistakes that were planned."""
import csv
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "practice-bank"))
import bank  # noqa: E402

LIST = ["List", "Payment", "From account", "Pounds", "Name", "Sort code", "Account number", "Reference"]
PLAN = ["Day", "Mistake", "Payment", "Pounds", "Name", "Sort code", "Account number", "Reference", "Text"]
MONDAY, TUESDAY, WEDNESDAY, THURSDAY = ("2027-01-04", "2027-01-05", "2027-01-06", "2027-01-07")
PRIYA = ("P-0001", "CLIENTS", "2500.00", "Priya Nambiar", "ZZ-00-02", "10261327")
CHARGES = ("F-0001", "CLIENTS", "2481.74", "Fernhaven payments account", "ZZ-00-09", "20000002")


class BankTest(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.exchange, self.state = Path(place.name) / "bank-exchange", Path(place.name) / "bank-data"
        self.to, self.back = self.exchange / "to-bank", self.exchange / "from-bank"
        self.to.mkdir(parents=True)
        self.back.mkdir()
        self.time(MONDAY, "13:20")

    def write(self, name, heading, rows):
        with open(self.to / name, "w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerows([heading, *rows])

    def read(self, name):
        with open(self.back / name, newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    def time(self, day, clock):
        (self.to / "practice-time.txt").write_text(f"{day}T{clock}")

    def work(self):
        """A new bank each time: it was closed and opened again."""
        bank.Bank(self.exchange, self.state).work()

    def send(self, number, *payments, name=None):
        self.write(name or f"list-{number}.csv", LIST, [(number, *payment, f"FERNHAVEN {payment[0]}") for payment in payments])
        self.work()

    def plan(self, day, mistake, payment="", pounds="", name="", sort_code="", account="", reference="", text=""):
        self.write(f"plan-{len(list(self.to.glob('plan-*')))}.csv", PLAN, [(day, mistake, payment, pounds, name, sort_code, account, reference, text)])
        self.work()

    def morning(self, day):
        self.time(day, "07:00")
        self.work()

    def lines(self, day, account="clients"):
        return [row for row in self.read(f"{account}-{day}.csv") if row["Line"] not in ("OPENING", "CLOSING")]

    def balances(self, day, account="clients"):
        rows = self.read(f"{account}-{day}.csv")
        return rows[0]["Pounds"], rows[-1]["Pounds"]


class AnswerTest(BankTest):
    def test_it_answers_each_line_of_the_list(self):
        self.send("L-270104", PRIYA, CHARGES)
        self.assertEqual([(row["Payment"], row["Answer"]) for row in self.read("answer-L-270104.csv")], [("P-0001", "Accepted"), ("F-0001", "Accepted")])

    def test_it_refuses_a_list_number_that_it_knows(self):
        self.send("L-270104", PRIYA)
        self.send("L-270104", PRIYA, name="list-L-270104-again.csv")
        self.assertEqual([(row["Answer"], row["Reason"]) for row in self.read("answer-L-270104-again.csv")], [("Refused", "LIST ALREADY RECEIVED")])

    def test_it_refuses_a_payment_number_that_it_has_paid(self):
        self.send("L-270104", PRIYA)
        self.send("L-270105", PRIYA)
        self.assertEqual([(row["Answer"], row["Reason"]) for row in self.read("answer-L-270105.csv")], [("Refused", "PAYMENT ALREADY PAID")])
        self.morning(TUESDAY)
        self.assertEqual(len(self.lines(MONDAY)), 1)

    def test_the_name_check_answers_in_four_ways(self):
        asked = [("Priya Nambiar", "ZZ-00-02", "10261327"), ("Grace Mary Hollinshead", "ZZ-00-03", "10110866"), ("Norrvik Pension Services AB", "ZZ-00-03", "10237570"),
                 ("Daniel Oduya", "ZZ-00-02", "10007919"), ("Somebody Else", "ZZ-00-02", "10261327"), ("Priya Nambiar", "ZZ-00-02", "10261328")]
        self.write("names-1.csv", ["Question", "Name", "Sort code", "Account number"], [(n, *row) for n, row in enumerate(asked)])
        self.work()
        self.assertEqual([row["Answer"] for row in self.read("names-1.csv")], ["Match", "Close match", "Not a match", "Cannot check", "Not a match", "Cannot check"])


class FileOfTheDayTest(BankTest):
    def test_without_a_plan_every_line_fits_and_the_file_adds_up(self):
        self.send("L-270104", PRIYA, CHARGES)
        self.write(f"fund-net-{MONDAY}.csv", ["Day", "Pounds"], [(MONDAY, "4981.74")])
        self.assertFalse((self.back / f"clients-{MONDAY}.csv").exists())
        self.morning(TUESDAY)
        self.assertEqual([(row["In or out"], row["Pounds"], row["Reference"], row["Text from the bank"]) for row in self.lines(MONDAY)],
                         [("Out", "2500.00", "FERNHAVEN P-0001", ""), ("Out", "2481.74", "FERNHAVEN F-0001", ""), ("In", "4981.74", "FUND NET", "")])
        self.assertEqual(self.balances(MONDAY), ("4100.00", "4100.00"))
        self.assertEqual([(row["In or out"], row["Pounds"], row["Account number"]) for row in self.lines(MONDAY, "fernhaven")], [("In", "2481.74", "20000001")])
        self.assertEqual(self.balances(MONDAY, "fernhaven"), ("50000.00", "52481.74"))

    def test_the_file_looks_like_the_practice_files(self):
        self.morning(TUESDAY)
        ours = (self.back / f"fernhaven-{MONDAY}.csv").read_text(encoding="utf-8")
        theirs = (PROJECT / "tests" / "bank-files" / f"fernhaven-{MONDAY}.csv").read_text(encoding="utf-8")
        self.assertEqual(ours.split(), theirs.split())

    def test_a_weekend_has_no_file_and_the_balance_goes_on(self):
        self.morning("2027-01-11")
        self.assertEqual(sorted(file.name for file in self.back.glob("clients-*")), [f"clients-2027-01-0{day}.csv" for day in (4, 5, 6, 7, 8)])

    def test_the_fund_managers_can_also_take_money(self):
        self.write(f"fund-net-{MONDAY}.csv", ["Day", "Pounds"], [(MONDAY, "-100.00")])
        self.morning(TUESDAY)
        self.assertEqual([(row["In or out"], row["Pounds"]) for row in self.lines(MONDAY)], [("Out", "100.00")])

    def test_it_says_until_when_it_has_worked(self):
        self.morning(TUESDAY)
        self.assertEqual((self.back / "practice-time.txt").read_text(), f"{TUESDAY}T07:00")


class PlannedMistakesTest(BankTest):
    """10 kinds of mistakes, and a refused payment."""
    def shown(self, day=MONDAY):
        return [(row["In or out"], row["Pounds"], row["Account number"], row["Reference"], row["Text from the bank"]) for row in self.lines(day)]

    def test_pay_twice(self):
        self.plan(MONDAY, "Pay twice", "P-0001")
        self.send("L-270104", PRIYA)
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("Out", "2500.00", "10261327", "FERNHAVEN P-0001", "")] * 2)

    def test_another_amount(self):
        self.plan(MONDAY, "Another amount", "P-0001", "2050.00")
        self.send("L-270104", PRIYA)
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("Out", "2050.00", "10261327", "FERNHAVEN P-0001", "")])

    def test_the_fund_managers_pay_another_amount(self):
        self.plan(MONDAY, "Another amount", "FUND NET", "90.00")
        self.write(f"fund-net-{MONDAY}.csv", ["Day", "Pounds"], [(MONDAY, "100.00")])
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("In", "90.00", "40000001", "FUND NET", "")])

    def test_another_account(self):
        self.plan(MONDAY, "Another account", "P-0001", account="10261372")
        self.send("L-270104", PRIYA)
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("Out", "2500.00", "10261372", "FERNHAVEN P-0001", "")])

    def test_a_line_too_few_arrives_one_working_day_later(self):
        self.plan(MONDAY, "A line too few", "P-0001")
        self.send("L-270104", PRIYA)
        self.morning(WEDNESDAY)
        self.assertEqual((self.shown(MONDAY), len(self.shown(TUESDAY))), ([], 1))
        self.assertEqual(self.balances(MONDAY), ("4100.00", "4100.00"))

    def test_a_payment_of_its_own(self):
        self.plan(MONDAY, "A payment of its own", "", "750.00", "J SMITH", "ZZ-00-05", "60000007", "ONLINE TRF")
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("Out", "750.00", "60000007", "ONLINE TRF", "")])

    def test_a_charge(self):
        self.plan(MONDAY, "A charge", "", "12.50", reference="BANK CHARGE DEC")
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [("Out", "12.50", "90000001", "BANK CHARGE DEC", "")])

    def test_a_returned_payment_with_a_text(self):
        self.send("L-270104", PRIYA)
        self.plan(TUESDAY, "A returned payment", "P-0001", text="ACCOUNT CLOSED")
        self.morning(WEDNESDAY)
        self.assertEqual(self.shown(TUESDAY), [("In", "2500.00", "10261327", "FERNHAVEN P-0001", "ACCOUNT CLOSED")])

    def test_money_from_a_sender(self):
        self.plan(TUESDAY, "Money from a sender", "", "500.00", "D ODUYA", "ZZ-00-05", "60000002", "FW1002 ISA")
        self.morning(WEDNESDAY)
        self.assertEqual((self.shown(MONDAY), self.shown(TUESDAY)), ([], [("In", "500.00", "60000002", "FW1002 ISA", "")]))

    def test_no_answer(self):
        self.plan(MONDAY, "No answer, but paid", "P-0001")
        self.plan(MONDAY, "No answer, not paid", "F-0001")
        self.send("L-270104", PRIYA, CHARGES)
        self.morning(TUESDAY)
        self.assertEqual(self.read("answer-L-270104.csv") if (self.back / "answer-L-270104.csv").exists() else [], [])
        self.assertEqual([row[3] for row in self.shown()], ["FERNHAVEN P-0001"])

    def test_no_file(self):
        self.plan(MONDAY, "No file")
        self.plan(TUESDAY, "No file")
        self.morning(WEDNESDAY)
        self.assertEqual(list(self.back.glob("clients-*")), [])
        self.morning(THURSDAY)
        self.assertEqual(len(list(self.back.glob("clients-*"))), 3)

    def test_a_refused_payment(self):
        self.plan(MONDAY, "Refuse", "P-0001", text="ACCOUNT CANNOT TAKE IT")
        self.send("L-270104", PRIYA)
        self.assertEqual([(row["Answer"], row["Reason"]) for row in self.read("answer-L-270104.csv")], [("Refused", "ACCOUNT CANNOT TAKE IT")])
        self.morning(TUESDAY)
        self.assertEqual(self.shown(), [])


class SeparateProgramTest(BankTest):
    def test_it_shares_no_code_with_the_tool(self):
        code = (PROJECT / "practice-bank" / "bank.py").read_text(encoding="utf-8")
        self.assertNotIn("from app", code)
        self.assertNotIn("import app", code)

    def test_the_tool_never_names_the_banks_folder_or_file(self):
        for file in (PROJECT / "app").rglob("*.py"):
            code = file.read_text(encoding="utf-8")
            self.assertFalse("practice-bank" in code or "practice_bank" in code, file.name)

    def test_it_runs_as_a_program_of_its_own(self):
        self.write("list-L-270104.csv", LIST, [("L-270104", *PRIYA, "FERNHAVEN P-0001")])
        done = subprocess.run([sys.executable, PROJECT / "practice-bank" / "bank.py", "--once", "--exchange", self.exchange, "--data", self.state],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.read("answer-L-270104.csv")[0]["At"], f"{datetime(2027, 1, 4, 13, 20):%Y-%m-%d %H:%M}")


if __name__ == "__main__":
    unittest.main()
