"""The time of the real data: always 4 January 2027, with the time of the laptop, and a new list when the laptop has a new date."""
import unittest
from datetime import datetime, timedelta

from helpers import AppTest, bank, words

from app.lists import CannotRelease, fingerprint
from app.own import PM
from app.tool import Tool


class RealDataTest(AppTest):
    DAYS = None

    def open(self):
        """The laptop's own clock is set by the test."""
        self.laptop = getattr(self, "laptop", datetime(2027, 3, 10, 12, 0))
        super().open()
        self.tool = Tool(self.folder, laptop=lambda: self.laptop, core_admin=self.core, complaints=self.tool.complaints)

    def at(self, text, bank_open=True):
        self.laptop = datetime.strptime(text, "%Y-%m-%d %H:%M")
        for _ in range(3):
            self.tool.run()
            if bank_open:
                bank.Bank(self.folder / "bank-exchange", self.place / "bank-data").work()
        self.tool.run()

    def release(self, number):
        self.tool.lists.release(number, fingerprint(self.tool.lists.on(number)), "payments", PM, self.tool.now())

    def on(self, number):
        return [row["number"] for row in self.tool.lists.on(number)]

    def monday(self):
        self.at("2027-03-10 12:00")
        self.at("2027-03-10 13:10")

    def test_the_day_stays_and_the_time_is_the_laptops(self):
        for laptop, shown in (("2027-03-10 03:00", "08:00"), ("2027-03-10 11:20", "11:20"), ("2027-03-13 22:45", "22:45")):
            self.at(laptop)
            self.assertEqual(f"{self.tool.now():%Y-%m-%d %H:%M}", f"2027-01-04 {shown}")

    def test_after_a_release(self):
        self.monday()
        self.release("L-270104")
        self.at("2027-03-10 13:20")
        late = self.approve("FW1022", 9000, ("teamleader", "Customer Services team leader", "2027-01-04 13:20"))
        self.at("2027-03-10 13:21")
        self.at("2027-03-11 09:00")
        self.at("2027-03-11 13:01")
        self.assertEqual(self.tool.lists.get("L-270104")["state"], "Answered")
        self.assertEqual(self.on("L-270104-2"), [late])
        self.assertEqual(len(list(self.tool.exchange.to.glob("list-*"))), 1)
        page = words(self.sign_in("payments").get("/lists"))
        self.assertIn("Today's list, 4 January 2027", page)
        self.assertNotIn("March", page)
        self.release("L-270104-2")
        self.at("2027-03-11 13:05")
        self.assertEqual(self.payment(late)["state"], "Sent")
        self.assertEqual([row["number"] for row in self.tool.lists.all()], ["L-270104-2", "L-270104"])

    def test_without_a_release(self):
        self.monday()
        late = self.approve("FW1022", 9000, ("teamleader", "Customer Services team leader", "2027-01-04 13:20"))
        self.at("2027-03-10 13:21")
        self.at("2027-03-11 09:00")  # the laptop was asleep at 15:30
        self.assertEqual(self.tool.lists.get("L-270104")["state"], "Not released in time")
        self.at("2027-03-11 13:01")
        self.assertLessEqual({"P-0004", late}, set(self.on("L-270104-2")))

    def test_an_approval_after_13_00_waits_for_the_next_list(self):
        self.monday()
        self.at("2027-03-11 13:30")
        self.assertEqual(sorted(self.on("L-270104-2")), ["P-0001", "P-0002", "P-0003", "P-0004"])
        late = self.approve("FW1022", 9000, ("teamleader", "Customer Services team leader", "2027-01-04 13:40"))
        self.at("2027-03-11 13:41")
        self.assertNotIn(late, self.on("L-270104-2"))
        self.assertEqual(self.payment(late)["state"], "Ready")
        self.at("2027-03-15 14:00")
        self.assertIn(late, self.on("L-270104-3"))

    def test_first_opened_after_13_00(self):
        """The list waits for the bank's name checks, and closes then by the same rule."""
        self.at("2027-03-10 14:05")
        self.assertEqual(sorted(self.on("L-270104")), ["P-0001", "P-0002", "P-0003", "P-0004"])

    def test_first_opened_after_13_00_without_the_bank(self):
        self.at("2027-03-10 14:05", bank_open=False)
        self.assertIsNone(self.tool.lists.get("L-270104"))
        self.at("2027-03-10 14:07", bank_open=False)
        self.assertEqual(self.tool.lists.get("L-270104")["state"], "Nothing to send")

    def test_after_15_30(self):
        self.at("2027-03-10 19:00")
        page = words(self.sign_in("payments").get("/"))
        self.assertIn("The bank is closed for today. You can try a whole day in the test copy.", page)

    def test_15_minutes_are_counted_and_not_read_from_the_clock(self):
        self.monday()
        self.laptop = datetime(2027, 3, 10, 15, 29)
        self.release("L-270104")
        self.at("2027-03-10 15:40", bank_open=False)
        self.assertEqual(self.tool.lists.without_answer(self.tool.now()), [])
        self.at("2027-03-11 00:10", bank_open=False)  # the page shows 08:00 of the same day
        self.assertEqual(len(self.tool.lists.without_answer(self.tool.now())), 4)
        self.assertEqual(len(list(self.tool.exchange.to.glob("list-*"))), 1)

    def test_a_release_in_the_first_second_of_a_new_date(self):
        self.monday()
        seen = fingerprint(self.tool.lists.on("L-270104"))
        self.laptop += timedelta(1)
        with self.assertRaises(CannotRelease):
            self.tool.lists.release("L-270104", seen, "payments", PM, self.tool.now())
        self.assertEqual(list(self.tool.exchange.to.glob("list-*")), [])

    def test_closing_the_tool_does_not_begin_a_new_day(self):
        self.monday()
        self.open()
        self.at("2027-03-10 13:15")
        self.assertEqual([row["number"] for row in self.tool.lists.all()], ["L-270104"])


if __name__ == "__main__":
    unittest.main()
