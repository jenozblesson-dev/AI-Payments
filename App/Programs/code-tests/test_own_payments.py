"""Tax, charges, compensation, fixed payees and tax relief."""
import unittest

from week import WeekTest

from app import own
from app import payments as p
from app.duties import CLAIM_PAID, CLAIM_PREPARED, CLAIM_SENT
from app.exact import pence
from app.payees import NotAChange


class PracticeDays(WeekTest):
    def test_charges_and_tax(self):
        self.monday()
        self.go("2027-01-05 08:01")
        charges = self.payment("F-0001")
        self.assertEqual((charges["kind"], charges["amount"], charges["state"]), (own.CHARGES, pence("2481.74"), p.NEEDS_APPROVAL))
        self.assertEqual(self.tool.own.sum_of("F-0001")["steps"], [["Monthly charges", 245674], ["Same-day charge", 2500]])
        self.tuesday()
        self.go("2027-01-06 08:01")
        tax = self.payment("F-0003")
        found = self.tool.own.sum_of("F-0003")
        self.assertEqual((tax["kind"], tax["amount"], found["due"]), (own.TAX, pence("2177.67"), "2027-01-22"))
        self.assertEqual([step[1] for step in found["steps"]], [195267, 22500])
        self.assertEqual(self.payment("F-0002")["from_account"], p.FERNHAVEN)

    def test_the_tax_stands_on_the_first_number(self):
        """P-0004 comes back and is sent again. Another payment with tax is refused."""
        self.plan("A returned payment", day="2027-01-05", payment="P-0004", text="ACCOUNT CLOSED")
        self.monday()
        self.go("2027-01-05 08:05")
        refused = self.approve("FW1003", 500, ("teamleader", "Customer Services team leader", "2027-01-05 08:00"), tax="90.50")
        self.plan("Refuse", payment=refused)
        self.tuesday()
        self.go("2027-01-06 08:05")
        self.assertEqual((self.payment(refused)["state"], self.payment("P-0004")["state"]), (p.REFUSED, p.CAME_BACK))
        self.assertEqual(self.tool.payments.all("kind = ?", [own.TAX])[0]["amount"], pence("2177.67"))
        self.go("2027-01-06 09:00")
        self.core.new_bank_account("FW1009", "Alastair Penhallow", "ZZ-00-01", "10063352", "2027-01-06")
        again = self.approve("FW1009", 10000, ("teamleader", "Customer Services team leader", "2027-01-11 09:00"), replaces="P-0004")
        self.go("2027-01-11 13:05")
        self.assertEqual((self.payment(again)["tax"], self.payment(again)["amount"], self.payment(again)["state"]), (0, pence("8047.33"), p.IN_LIST))


class QuietDays(WeekTest):
    DAYS = []

    def prepared(self, pounds, kind=own.CHARGES, reason="test"):
        with self.tool.database.change() as db:
            return self.tool.own.prepare(db, self.now, kind, pence(pounds), reason, to=self.tool.payees.get("fernhaven"))

    def test_one_or_two_approvals(self):
        small, large = self.prepared(25000, reason="a"), self.prepared("25000.01", reason="b")
        self.approve_own(small, large)
        self.go()
        self.assertEqual((self.payment(small)["state"], self.payment(large)["state"]), (p.READY, p.NEEDS_APPROVAL))
        with self.assertRaises(own.NotAllowed):
            self.approve_own(large)
        self.tool.own.approve(large, "headfinance", own.HF, self.now)
        self.go()
        self.assertEqual(self.payment(large)["state"], p.READY)

    def test_a_new_number_for_hmrc(self):
        payees = self.tool.payees
        payees.ask_change("hmrc", "ZZ-00-08", "30000009", "payments", own.PM, self.now)
        self.assertEqual(payees.get("hmrc")["account_number"], "30000001")
        with self.assertRaises(NotAChange):
            payees.agree("hmrc", "payments", own.PM, self.now)
        payees.agree("hmrc", "headfinance", own.HF, self.now)
        self.assertEqual((payees.get("hmrc")["account_number"], payees.changes()), ("30000009", []))
        for wrong in (("hmrc", "12-34-56", "30000009"), ("hmrc", "ZZ-00-08", "3000"), ("nobody", "ZZ-00-08", "30000009")):
            with self.assertRaises(NotAChange):
                payees.ask_change(*wrong, "payments", own.PM, self.now)

    def test_a_changed_payee_stops_an_older_payment(self):
        number = self.prepared(100)
        self.approve_own(number)
        self.tool.payees.ask_change("fernhaven", "ZZ-00-09", "20000009", "payments", own.PM, self.now)
        self.tool.payees.agree("fernhaven", "headfinance", own.HF, self.now)
        self.go()
        self.assertEqual((self.payment(number)["state"], self.payment(number)["why"]), (p.NEEDS, "The account of this fixed payee has changed."))

    def test_the_pot_below_zero_goes_the_other_way(self):
        self.core.release_charges(-5000, self.now)
        self.go("2027-01-05 08:01")
        found = self.tool.payments.all("kind = ?", [own.CHARGES])[0]
        self.assertEqual((found["from_account"], found["account_number"], found["amount"]), (p.FERNHAVEN, "20000001", 5000))
        self.approve_own(found["number"])
        self.release(5)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.core.pots("2027-01-05")["charges"], self.tool.balance.last()["gap"], self.tool.balance.last(p.FERNHAVEN)["gap"]), (0, 0, 0))

    def pays(self, pounds, day=4):
        self.plan("Money from a sender", day=f"2027-01-{day:02}", pounds=pounds, name="MRS M TILBROOK", sort_code="ZZ-00-05", account_number="60000003", reference="FW1003 PENSION")

    def test_a_claim_for_tax_relief(self):
        self.pays("1500.00")
        self.go("2027-01-06 08:05")
        claim = self.tool.duties.claims()[0]
        self.assertEqual((claim["total"], claim["state"]), (37500, CLAIM_PREPARED))
        with self.assertRaises(own.NotAllowed):
            self.tool.duties.approve_claim(claim["number"], "headfinance", own.HF, self.now)
        self.tool.duties.approve_claim(claim["number"], "payments", own.PM, self.now)
        self.assertIn("C-0001,FW1003", (self.folder / "practice-outbox" / "claim-C-0001.csv").read_text())
        self.assertEqual(self.tool.duties.claims()[0]["state"], CLAIM_SENT)
        self.plan("Money from a sender", day="2027-01-07", pounds="375.00", name="HM Revenue and Customs", sort_code="ZZ-00-08", account_number="30000001", reference="RELIEF C-0001")
        self.go("2027-01-08 08:05")
        self.assertEqual(self.tool.duties.claims()[0]["state"], CLAIM_PAID)
        self.assertEqual(self.tool.balance.last()["gap"], 0)
        self.go("2027-01-11 08:05")
        self.assertEqual((self.tool.balance.last()["gap"], self.tool.balance.last()["there"]), (0, 410000))

    def test_a_small_claim_waits(self):
        self.core.change_account("FW1003", monthly=1)
        self.pays("150.00")
        self.go("2027-01-06 08:05")
        self.assertEqual((self.tool.duties.claims(), [row["relief"] for row in self.tool.duties.expected("2027-01-05")]), ([], [3750]))
        self.pays("151.00", day=7)  # another amount, because the same one within 5 working days waits for a person
        self.go("2027-02-08 08:05")
        self.assertEqual([row["total"] for row in self.tool.duties.claims()], [7525])


if __name__ == "__main__":
    unittest.main()
