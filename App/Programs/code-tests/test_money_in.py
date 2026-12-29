"""Money that comes in is booked alone only when all 6 booking checks are true. Everything else waits for a person."""
import unittest

from week import WeekTest

from app import differences as d
from app import own
from app import payments as p
from app.alone import BOOKING
from app.candidates import candidates
from app.exact import pence
from app.moneyin import ASK, BOOK_IT, NOT_OURS
from app.names import could_be, is_client


class NamesTest(unittest.TestCase):
    def test_the_sender_is_the_client(self):
        for sender, name in (("D ODUYA", "Daniel Oduya"), ("MRS M TILBROOK", "Margaret Tilbrook"), ("Daniel Oduya", "Daniel Oduya"), ("dr. d. oduya", "Daniel Oduya"), ("AMINA KARROUBI-LANE", "Amina Karroubi-Lane"),
                             ("TIDEWELL LOGISTICS LIMITED", "Tidewell Logistics Ltd"), ("G M HOLLINSHEAD", "Grace M Hollinshead"), ("G HOLLINSHEAD", "Gareth Hollinshead")):
            self.assertTrue(is_client(sender, [name]), sender)

    def test_the_sender_is_not_the_client(self):
        for sender, name in (("G HOLLINSHEAD", "Grace M Hollinshead"), ("KESTREL MOTORS LTD", "Quayside Marine Supplies Ltd"), ("ODUYA", "Daniel Oduya"), ("P ODUYA", "Daniel Oduya"), ("DAVID ODUYA", "Daniel Oduya"),
                             ("D ODUYA-SMITH", "Daniel Oduya"), ("", "Daniel Oduya"), ("TIDEWELL", "Tidewell Logistics Ltd"), ("D ODUYA LTD", "Daniel Oduya")):
            self.assertFalse(is_client(sender, [name]), sender)

    def test_a_hint_is_wider(self):
        self.assertTrue(could_be("G HOLLINSHEAD", ["Grace M Hollinshead"]))
        self.assertFalse(could_be("P HOLLINSHEAD", ["Grace M Hollinshead"]))


class MoneyInTest(WeekTest):
    DAYS = []

    def sender(self, pounds, name, reference, number="60000002", day=4):
        self.plan("Money from a sender", day=f"2027-01-{day:02}", pounds=f"{pounds}", name=name, sort_code="ZZ-00-05", account_number=number, reference=reference)

    def tuesday_morning(self):
        self.go("2027-01-05 08:00")

    def difference(self, line):
        return self.tool.differences.get(line["difference"])

    def test_each_check_broken_in_turn(self):
        for number, pounds, name, reference in ((1, 700, "D ODUYA", "FW1O02 ISA"), (2, 701, "KESTREL MOTORS LTD", "FW1002"), (3, 499, "D ODUYA", "FW1002"), (5, "25000.01", "TIDEWELL LOGISTICS LTD", "FW1022")):
            self.sender(pounds, name, reference)
        self.sender(5000, "D ODUYA", "FW1002 ISA")
        self.sender(5000, "D ODUYA", "FW1002 ISA AGAIN")
        self.tuesday_morning()
        lines = {row["pence"]: row for row in self.tool.matching.lines("day = '2027-01-04' AND way = 'In'")}
        self.assertEqual(self.difference(lines[70000])["kind"], d.UNKNOWN)
        for pounds, check in (("701", 2), ("499", 3), ("25000.01", 5)):
            found = self.difference(lines[pence(pounds)])
            self.assertEqual((found["kind"], [number for number, _ in found["facts"]["checks"]]), (d.CHECK_FAILED, [check]), pounds)
        good, again = [row for row in self.tool.matching.lines("pence = 500000 AND way = 'In'")]
        self.assertEqual((good["step"], good["settled"], good["result"]), ("Booked", "2027-01-05", "Booked alone: FW1002"))
        self.assertEqual([number for number, _ in self.difference(again)["facts"]["checks"]], [4])
        self.assertEqual([row["client_id"] for row in self.core.database.rows("SELECT * FROM money_in")], ["FW1002"])

    def test_two_clients_with_one_name(self):
        self.sender(1600, "G HOLLINSHEAD", "FW1014", "60000001")
        self.sender(1800, "G HOLLINSHEAD", "SAVINGS", "60000001")
        self.tuesday_morning()
        first, second = self.tool.matching.lines("day = '2027-01-04' AND way = 'In' AND pence IN (160000, 180000)")
        self.assertEqual((first["step"], first["client_id"]), ("Booked", "FW1014"))
        self.assertEqual([row["client_id"] for row in candidates(second, self.core)], ["FW1014", "FW1015"])

    def test_booking_alone_is_off(self):
        self.tool.alone.turn(BOOKING, False, "payments", self.now)
        self.sender(5000, "D ODUYA", "FW1002 ISA")
        self.sender(1500, "MRS M TILBROOK", "FW1003 PENSION", "60000003")
        self.tuesday_morning()
        self.assertEqual({row["pence"] for _, row in self.tool.money_in.open_lines()}, {100000, 500000, 150000})
        self.assertEqual(self.tool.alone.all("job = 'PAY-1'"), [])

    def test_a_person_chooses(self):
        self.sender(10000, "KESTREL MOTORS LTD", "FW1024", "60000005")
        self.sender(2000, "B ROTHWELL", "TOP UP", "60000004")
        self.sender(700, "J SMITH", "HELLO", "60000007")
        self.tuesday_morning()
        kestrel, rothwell, smith = (self.line_from(name) for name in ("KESTREL MOTORS LTD", "B ROTHWELL", "J SMITH"))
        decide = self.tool.money_in.decide
        decide(kestrel["line"], ASK, "FW1024", "payments", own.PM, self.now)
        task = self.core.tasks()[-1]
        self.assertEqual((task["team"], task["client_id"]), ("Customer Services", "FW1024"))
        self.assertIn("Is this money from you, and what is it for?", task["text"])
        self.assertIsNone(self.difference(kestrel)["closed"])
        decide(rothwell["line"], BOOK_IT, "FW1019", "payments", own.PM, self.now)
        self.assertEqual(self.difference(rothwell)["how"], "Booked for FW1019")
        with self.assertRaises(own.NotAllowed):
            decide(rothwell["line"], BOOK_IT, "FW1019", "payments", own.PM, self.now)
        for job in (own.HF, "Head of Compliance", "Customer Services adviser"):
            with self.assertRaises(own.NotAllowed):
                decide(smith["line"], NOT_OURS, "", "x", job, self.now)
        for client in ("", "FW9999", "SMITH"):
            with self.assertRaises(own.NotAllowed):
                decide(smith["line"], BOOK_IT, client, "payments", own.PM, self.now)
        decide(smith["line"], NOT_OURS, "", "payments", own.PM, self.now)
        back = self.tool.payments.all("kind = ?", [own.SENT_BACK])[0]
        self.assertEqual((back["amount"], back["account_number"], back["state"]), (70000, "60000007", p.NEEDS_APPROVAL))

    def test_money_that_nobody_recognised(self):
        self.go("2027-01-13 09:00")
        self.assertEqual(self.tool.payments.all("kind = ?", [own.SENT_BACK]), [])
        self.go("2027-01-14 08:01")
        back = self.tool.payments.all("kind = ?", [own.SENT_BACK])[0]
        self.assertEqual((back["amount"], back["name"], back["account_number"]), (100000, "G HOLLINSHEAD", "60000001"))
        self.approve_own(back["number"])
        self.release(14)
        self.go("2027-01-15 08:05")
        self.assertEqual(self.tool.money_in.open_lines(), [])
        self.assertEqual((self.tool.balance.last()["gap"], self.tool.balance.last()["there"]), (0, 310000))

    def test_booked_after_the_way_back_was_prepared(self):
        self.go("2027-01-14 08:01")
        back = self.tool.payments.all("kind = ?", [own.SENT_BACK])[0]
        line = self.tool.money_in.open_lines()[0][1]
        self.tool.money_in.decide(line["line"], BOOK_IT, "FW1015", "payments", own.PM, self.now)
        self.assertEqual(self.payment(back["number"])["state"], p.CANCELLED)

    def test_money_for_the_wrong_account_of_ours_is_never_booked(self):
        """A payment number in the reference of a stranger changes nothing."""
        self.sender(2500, "X STRANGER", "FERNHAVEN P-0001", "60000009")
        self.approve("FW2001", 2500)
        self.go()
        self.release(4)
        self.tuesday_morning()
        self.assertEqual(self.payment("P-0001")["state"], p.SENT)
        self.assertEqual(self.difference(self.line_from("X STRANGER"))["kind"], d.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
