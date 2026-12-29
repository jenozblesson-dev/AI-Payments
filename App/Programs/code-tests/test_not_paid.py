"""A payment, or a part of it, that did not reach its receiver is paid once more, and counted only once. The word that a client may see."""
import unittest

from helpers import PM, TL
from week import WeekTest

from app import differences as d
from app import own
from app import payments as p
from app.differences import AGAIN, AGAIN_BY_US, REST, REST_BY_US
from app.exact import pence
from app.payments import for_the_client

HF = own.HF
OTHER = dict(sort_code="ZZ-00-02", account_number="10261372")


class NotPaidTest(WeekTest):
    DAYS = []

    def compensation(self):
        """100 pounds for FW1001, on the list of 4 January."""
        self.tool.complaints.approve("CMP-0001", "FW1001", pence(100), [("teamleader", TL, "2027-01-04 09:30")])
        self.go()
        return self.tool.payments.all("source = 'Complaints agent'")[0]["number"]

    def one(self, kind):
        return self.tool.differences.all("kind = ? AND closed IS NULL", [kind])[0]

    def decide(self, kind, choice, job=PM):
        found = self.one(kind)
        self.assertIn(choice, self.tool.differences.choices(found, job, self.now.date()))
        self.tool.differences.decide(found["number"], choice, "payments" if job == PM else "headfinance", job, self.now)

    def gaps(self):
        return [self.tool.balance.last(account)["gap"] for account in (p.CLIENTS_MONEY, p.FERNHAVEN)]

    def kinds(self):
        return sorted(row["kind"] for row in self.tool.differences.open_ones() if row["kind"] != d.UNKNOWN)

    def start_again(self):
        for name, job in (("payments", PM), ("headfinance", HF)):
            self.tool.stops.start_again(self.now, name, job, "The money is back")

    # Core admin's payments

    def test_core_admin_is_told_only_once(self):
        """The tool closes between telling core admin and saving its own step."""
        number = self.approve("FW2001", 2500)
        self.plan("Another amount", payment=number, pounds="2400.00")
        self.release(4)
        self.go("2027-01-05 08:05")
        going_out, change = self.core.pots("2027-01-05")["going_out"], self.tool.differences.close

        def closed_too_early(*_, **__):
            raise KeyboardInterrupt
        self.tool.differences.close = closed_too_early
        with self.assertRaises(KeyboardInterrupt):
            self.decide(d.OTHER_AMOUNT, REST)
        self.tool.differences.close = change
        self.decide(d.OTHER_AMOUNT, REST)
        self.assertEqual(self.core.pots("2027-01-05")["going_out"], going_out + pence(100))
        self.assertEqual(self.payment(number)["state"], p.SENT)

    def test_a_payment_that_was_not_paid_does_not_count_in_check_7(self):
        first = self.approve("FW2001", 20000)
        self.plan("Another account", payment=first, **OTHER)
        self.release(4)
        self.plan("Money from a sender", day="2027-01-05", pounds="20000.00", name="Priya Nambiar", reference=f"FERNHAVEN {first}", **OTHER)
        self.go("2027-01-06 08:05")
        self.decide(d.OTHER_ACCOUNT, AGAIN)
        again = self.approve("FW2001", 20000, ("teamleader", TL, "2027-01-06 08:30"))
        self.go("2027-01-06 09:00")
        self.assertEqual(self.payment(again)["state"], p.READY)

    def test_only_the_part_that_the_client_got_counts(self):
        """19,000 of 20,000 pounds arrived. With 6,000 more it is exactly the limit, and with a penny more a person decides."""
        for client, more, state in (("FW2001", "6000", p.READY), ("FW2003", "6000.01", p.NEEDS)):
            with self.subTest(client=client):
                first = self.approve(client, 20000)
                self.go()
                with self.tool.database.change() as db:
                    self.tool.payments.change(db, first, state=p.SENT, not_paid=pence(1000))
                second = self.approve(client, more)
                self.go()
                self.assertEqual(self.payment(second)["state"], state)

    def test_a_small_missing_part_can_have_two_approvals(self):
        part = self.approve("FW2001", 100, ("teamleader", TL, "2027-01-04 10:00"), ("payments", PM, "2027-01-04 10:05"), kind="Missing part of a withdrawal")
        self.go()
        self.assertEqual(self.payment(part)["state"], p.READY)

    # Compensation. It keeps its approvals

    def test_the_rest_of_a_compensation(self):
        number = self.compensation()
        self.plan("Another amount", payment=number, pounds="60.00")
        self.release(4)
        self.go("2027-01-05 08:05")
        self.assertNotIn(REST, self.tool.differences.choices(self.one(d.OTHER_AMOUNT), PM, self.now.date()))
        self.decide(d.OTHER_AMOUNT, REST_BY_US)
        rest = self.tool.payments.all("replaces = ?", [number])[0]
        self.assertEqual((rest["amount"], rest["kind"], rest["approvals"], rest["account_number"]), (pence(40), own.COMPENSATION, self.payment(number)["approvals"], self.payment(number)["account_number"]))
        self.go("2027-01-05 09:00")
        self.assertEqual(self.payment(rest["number"])["state"], p.READY)
        self.release(5)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.payment(rest["number"])["state"], self.gaps(), self.kinds()), (p.SENT, [0, 0], []))

    def test_a_compensation_that_went_to_another_account(self):
        number = self.compensation()
        self.plan("Another account", payment=number, **OTHER)
        self.release(4)
        self.go("2027-01-05 08:05")
        self.go("2027-01-13 08:05")
        self.decide(d.OTHER_ACCOUNT, AGAIN_BY_US, HF)
        again = self.tool.payments.all("replaces = ?", [number])
        self.assertEqual([row["amount"] for row in again], [pence(100)])
        self.start_again()
        self.release(13)
        self.go("2027-01-14 08:05")
        self.assertEqual((self.payment(again[0]["number"])["state"], self.tool.payments.all("kind = ?", [own.TOP_UP])), (p.SENT, []))
        self.assertEqual((self.gaps(), self.kinds()), ([0, -pence(100)], [d.OTHER_ACCOUNT]))

    # Our own payments. They are approved as usual

    def test_the_rest_of_the_charges(self):
        self.charges(paid="2000.00")
        self.go("2027-01-06 08:05")
        self.decide(d.OTHER_AMOUNT, REST_BY_US)
        rest = self.tool.payments.all("replaces = 'F-0001'")[0]
        self.assertEqual((rest["amount"], rest["kind"], rest["state"], rest["approvals"]), (pence("481.74"), own.CHARGES, p.NEEDS_APPROVAL, []))
        self.assertEqual(self.kinds(), [])
        self.go("2027-01-06 09:00")
        self.go("2027-01-07 08:05")
        self.assertEqual(self.gaps(), [0, 0])
        self.approve_own(rest["number"])
        self.release(7)
        self.go("2027-01-08 08:05")
        self.assertEqual((self.payment(rest["number"])["state"], self.gaps(), self.kinds(), self.core.pots("2027-01-07")["charges"]), (p.SENT, [0, 0], [], 0))

    def charges(self, paid=None, **other):
        self.core.release_charges(pence("2481.74"), self.now)
        self.go("2027-01-05 08:05")
        self.plan("Another amount", payment="F-0001", pounds=paid) if paid else self.plan("Another account", payment="F-0001", **other)
        self.approve_own("F-0001")
        self.release(5)

    def test_charges_that_went_to_another_account(self):
        self.charges(**OTHER)
        self.go("2027-01-06 08:05")
        self.assertIn(d.OTHER_ACCOUNT, self.kinds())
        self.go("2027-01-14 08:05")
        self.decide(d.OTHER_ACCOUNT, AGAIN_BY_US, HF)
        again = self.tool.payments.all("replaces = 'F-0001'")[0]
        self.assertEqual((again["amount"], again["state"]), (pence("2481.74"), p.NEEDS_APPROVAL))
        self.go("2027-01-15 08:05")
        self.assertEqual((self.gaps(), self.kinds()), ([-pence("2481.74"), 0], [d.OTHER_ACCOUNT]))

    def test_the_bank_gives_interest(self):
        """Our account pays none, so it is a mistake. Nobody can close it, and it closes when the bank takes it back."""
        ours = self.tool.payees.get("clients")
        bank = dict(name="Bank", sort_code=ours["sort_code"], account_number="00000000", pounds="3.10")
        self.plan("Money from a sender", day="2027-01-04", reference="INTEREST", **bank)
        self.go("2027-01-05 08:05")
        found = self.one(d.BANK_CHARGE)
        self.assertEqual([self.tool.differences.choices(found, job, self.now.date()) for job in (PM, HF)], [{}, {}])
        self.plan("A payment of its own", day="2027-01-05", reference="INTEREST BACK", **bank)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.kinds(), self.gaps()), ([], [0, 0]))


class ForTheClientTest(WeekTest):
    DAYS = []

    def word(self, number):
        return for_the_client(self.payment(number))

    def test_the_word_does_not_change_because_of_a_stop(self):
        number = self.approve("FW2001", 2500)
        self.go()
        self.assertEqual(self.word(number), "Approved")
        self.core.stop_client("FW2001")
        self.go()
        self.assertEqual((self.payment(number)["state"], self.word(number)), (p.ON_HOLD, "Approved"))
        self.core.stop_client("FW2001", False)
        with self.tool.database.change() as db:
            self.tool.stops.stop(db, self.now, "The tool", "A payment that we did not send")
        self.go()
        self.assertEqual(self.word(number), "Approved")
        self.start_again()
        self.release(4)
        self.assertEqual(self.word(number), "Paid")

    def start_again(self):
        for name, job in (("payments", PM), ("headfinance", HF)):
            self.tool.stops.start_again(self.now, name, job, "The money is back")

    def test_the_word_of_every_state(self):
        words = {state: for_the_client({"state": state}) for state in (*p.OPEN, p.NEEDS_APPROVAL, p.NO_ANSWER, p.SENT, p.CAME_BACK, p.REFUSED, p.CANCELLED)}
        self.assertEqual({words[state] for state in (*p.OPEN, p.NO_ANSWER)}, {"Approved"})
        self.assertEqual((words[p.SENT], words[p.CAME_BACK], words[p.REFUSED], words[p.CANCELLED]), ("Paid", "Came back", "Came back", None))


if __name__ == "__main__":
    unittest.main()
