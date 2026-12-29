"""Our own tax or charges that the bank refused, or that came back, are prepared again after one click, and are never paid twice. A top-up is prepared again by the tool."""
import json
import threading
import unittest

from helpers import AppTest, words

from app import differences as d
from app import own
from app import payments as p
from app.balance import AGAIN as STILL_TO_PAY
from app.balance import WAITING
from app.exact import pence
from app.lists import CannotRelease, fingerprint

AGAIN = "Prepare the payment again"
CLOSED = "ACCOUNT CLOSED"


class OwnAgainTest(AppTest):
    def tax(self, pounds="2177.67"):
        """The tax of the month until 5 January. Core admin's pot holds the money, and it left the funds today."""
        with self.core.database.change() as db:
            for pot in ("tax", "units_sold"):
                self.core._move(db, self.now.date(), "Test", pot, pence(pounds))
        with self.tool.database.change() as db:
            return self.tool.own.prepare(db, self.now, own.TAX, pence(pounds), "tax 2027-01-05", [("The sum", pence(pounds))], self.tool.payees.get("hmrc"), due="2027-01-22")

    def charges(self, pounds="2481.74"):
        """Released today. The payment is prepared the next morning."""
        self.core.release_charges(pence(pounds), self.now)

    def ours(self, kind=own.TAX):
        return self.tool.payments.all("kind = ?", [kind])

    def states(self, kind=own.TAX):
        return [row["state"] for row in self.ours(kind)]

    def send(self, day, *numbers, month=1):
        """Approved in the morning, released at 13:14."""
        self.go(f"2027-{month:02}-{day:02} 08:05")
        for number in numbers:
            for job, name in ((own.PM, "payments"), (own.HF, "headfinance")):
                if job in own.still_needed(self.payment(number)):
                    self.tool.own.approve(number, name, job, self.now)
        self.go(f"2027-{month:02}-{day:02} 13:14")
        found = self.tool.lists.of_day(self.now.date())
        self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)
        self.go()

    def refuse(self, day, number, **more):
        self.plan("Refuse", payment=number, text=CLOSED)
        self.send(day, number, **more)
        self.assertEqual(self.payment(number)["state"], p.REFUSED)

    def bring_back(self, day, number, comes_on):
        self.plan("A returned payment", day=f"2027-01-{comes_on:02}", payment=number, text=CLOSED)
        self.send(day, number)

    def again(self, number):
        with self.tool.lock:
            return self.tool.own.prepare_again(number, "payments", own.PM, self.now)

    def right(self):
        """The bank holds what it should, in both accounts, and nothing is stopped."""
        self.assertEqual([self.tool.balance.last(account)["gap"] for account in (p.CLIENTS_MONEY, p.FERNHAVEN)], [0, 0], self.now)
        self.assertIsNone(self.tool.stops.now())

    def mornings(self, *days, month=1):
        for day in days:
            self.go(f"2027-{month:02}-{day:02} 08:05")
            self.right()

    def back_differences(self):
        return self.tool.differences.open_ones(kind=d.CAME_BACK)

    def page(self, name, address):
        return words(self.sign_in(name).get(address))


    def test_refused_tax_and_charges_that_came_back(self):
        tax = self.tax()
        self.charges()
        self.mornings(5)
        charges = self.ours(own.CHARGES)[0]["number"]
        self.plan("Refuse", payment=tax, text=CLOSED)
        self.plan("A returned payment", day="2027-01-06", payment=charges, text=CLOSED)
        self.send(5, tax, charges)
        self.mornings(6, 7)
        self.assertEqual((self.states(), self.states(own.CHARGES)), ([p.REFUSED], [p.CAME_BACK]))
        self.assertEqual([row["owner"] for row in self.back_differences()], [d.PAYMENTS])
        for number in (tax, charges):
            windows = [self.sign_in("payments") for _ in range(2)]
            answers = []
            clicks = [threading.Thread(target=lambda one=one: answers.append(one.post(f"/payments/{number}/again", follow_redirects=False).headers["location"])) for one in windows]
            [click.start() for click in clicks]
            [click.join() for click in clicks]
            self.assertEqual(len(set(answers)), 1)  # the second click shows the payment that is there already
        new_tax, new_charges = self.ours()[1], self.ours(own.CHARGES)[1]
        self.assertEqual((len(self.ours()), len(self.ours(own.CHARGES))), (2, 2))
        self.assertEqual([(row["state"], row["approvals"], row["replaces"]) for row in (new_tax, new_charges)], [(p.NEEDS_APPROVAL, [], tax), (p.NEEDS_APPROVAL, [], charges)])
        self.assertEqual((new_tax["amount"], new_charges["amount"]), (pence("2177.67"), pence("2481.74")))
        self.mornings(8)
        self.assertEqual(len(self.back_differences()), 1)  # until the new payment is sent
        self.send(8, new_tax["number"], new_charges["number"])
        self.assertEqual(self.back_differences(), [])
        self.mornings(11, 12)
        self.assertEqual((self.states(), self.states(own.CHARGES)), ([p.REFUSED, p.SENT], [p.CAME_BACK, p.SENT]))
        self.assertEqual([self.core.pots("2027-01-12")[pot] for pot in ("tax", "charges")], [0, 0])

    def test_the_deadline_stays_and_is_late_afterwards(self):
        tax = self.tax()
        self.refuse(4, tax)
        for moment, said, not_said in (("2027-01-21 08:05", "HMRC must have it by 22 January 2027", "Late"), ("2027-01-22 08:05", "HMRC must have it by 22 January 2027", "Late"),
                                       ("2027-01-25 08:05", "Late: HMRC should have had it by 22 January 2027", "must have it")):
            self.go(moment)
            for name in ("payments", "headfinance"):
                home, page = self.page(name, "/"), self.page(name, f"/payments/{tax}")
                self.assertIn(f"The bank refused {tax}, Tax for HMRC, 2,177.67 pounds: {CLOSED} {said}", home)
                self.assertIn(said, page)
                self.assertNotIn(not_said, home + page)
                self.assertEqual((AGAIN in home, AGAIN in page), (name == "payments",) * 2)
        new = self.again(tax)
        self.assertEqual(self.tool.own.sum_of(new)["due"], "2027-01-22")
        for name in ("payments", "headfinance"):
            self.assertIn("Late: HMRC should have had it by 22 January 2027", self.page(name, f"/payments/{new}"))
            self.assertNotIn(f"The bank refused {tax}", self.page(name, "/"))
        self.assertIn(f"Next payment {new}", self.page("payments", f"/payments/{tax}"))
        self.assertNotIn(AGAIN, self.page("payments", f"/payments/{tax}"))

    def test_no_button_while_the_bank_has_not_answered(self):
        for mistake in ("No answer, not paid", "No answer, but paid"):
            with self.subTest(mistake):
                self.setUp()
                tax = self.tax()
                self.plan(mistake, payment=tax)
                self.send(4, tax)
                self.go("2027-01-04 14:00")
                self.assertEqual(self.payment(tax)["state"], p.NO_ANSWER)
                self.assertNotIn(AGAIN, self.page("payments", "/") + self.page("payments", f"/payments/{tax}"))
                self.assertEqual(self.sign_in("payments").post(f"/payments/{tax}/again").status_code, 200)
                self.assertEqual(len(self.ours()), 1)

    # The money is counted once, whatever happens to the next payment

    def test_it_came_back_the_next_was_refused_and_the_third_came_back(self):
        first = self.tax()
        self.bring_back(4, first, comes_on=5)
        self.mornings(5, 6)
        second = self.again(first)
        self.refuse(6, second)
        self.mornings(7)
        third = self.again(second)
        self.bring_back(7, third, comes_on=8)
        self.mornings(8, 11)
        self.assertEqual([row["payment"] for row in self.back_differences()], [third])
        fourth = self.again(third)
        self.send(11, fourth)
        self.mornings(12, 13)
        self.assertEqual((self.states(), self.core.pots("2027-01-13")["tax"], self.back_differences()), ([p.CAME_BACK, p.REFUSED, p.CAME_BACK, p.SENT], 0, []))

    def test_the_rest_of_the_tax_was_refused_and_then_came_back(self):
        """The bank paid 677.67 pounds too little. The payment for the rest has the same way back."""
        first = self.tax()
        self.plan("Another amount", payment=first, pounds="1500.00")
        self.send(4, first)
        self.morning_with_a_gap(5)
        found = self.tool.differences.open_ones(kind=d.OTHER_AMOUNT)[0]
        self.tool.differences.decide(found["number"], d.REST_BY_US, "payments", own.PM, self.now)
        rest = self.ours()[-1]["number"]
        self.refuse(5, rest)
        self.mornings(6)
        third = self.again(rest)
        self.assertEqual((self.payment(third)["amount"], self.tool.own.sum_of(third)["due"]), (pence("677.67"), "2027-01-22"))
        self.bring_back(6, third, comes_on=7)
        self.mornings(7, 8)
        self.send(8, self.again(third))
        self.mornings(11, 12)
        self.assertEqual(self.core.pots("2027-01-12")["tax"], 0)

    def morning_with_a_gap(self, day):
        self.go(f"2027-01-{day:02} 08:05")
        self.assertIsNone(self.tool.stops.now())

    def test_charges_that_go_the_other_way(self):
        """We gave back more than we took, so Fernhaven pays the clients' account. This comes back too, and then it is refused."""
        self.charges(-100)
        self.mornings(5)
        first = self.ours(own.CHARGES)[0]
        self.assertEqual((first["from_account"], first["amount"]), (p.FERNHAVEN, pence(100)))
        self.bring_back(5, first["number"], comes_on=6)
        self.mornings(6, 7)
        second = self.again(first["number"])
        self.assertEqual([self.payment(second)[part] for part in ("from_account", "account_number")], [first["from_account"], first["account_number"]])
        self.refuse(7, second)
        self.mornings(8)
        self.send(8, self.again(second))
        self.mornings(11, 12)
        self.assertEqual((self.core.pots("2027-01-12")["charges"], self.back_differences()), (0, []))

    def bank_writes(self, change):
        """Changes the lines that the practice bank has ready for its next files."""
        saved = next((self.place / "bank-data").rglob("*.json"))
        state = json.loads(saved.read_text(encoding="utf-8"))
        state["lines"] = change(state["lines"])
        saved.write_text(json.dumps(state), encoding="utf-8")

    def test_charges_that_came_back_before_they_arrived(self):
        """The line in Fernhaven's payments account is missing on the first morning. After the return nobody waits for it any more."""
        self.charges()
        self.mornings(5)
        first = self.ours(own.CHARGES)[0]["number"]
        self.bring_back(5, first, comes_on=7)
        self.bank_writes(lambda lines: [line for line in lines if (line[0], line[1]) != ("FERNHAVEN", "2027-01-05")])
        self.go("2027-01-06 08:05")
        self.assertEqual([row["account"] for row in self.tool.differences.open_ones(kind=d.NOT_THERE_YET)], [p.FERNHAVEN])
        self.mornings(8)
        self.assertEqual(self.tool.differences.open_ones(kind=d.NOT_THERE_YET), [])

    # The old payment stays where it is

    def test_the_old_payment_never_goes_out_as_well(self):
        old = self.tax()
        self.refuse(4, old)
        new = self.again(old)
        for step in (lambda: self.tool.own.approve(old, "payments", own.PM, self.now), lambda: self.tool.lists.put_back(old, "payments", self.now), lambda: self.tool.lists.send_again(old, "payments", self.now),
                     lambda: self.tool.lists.release_top_up(old, "headfinance", own.HF, self.now)):
            with self.assertRaises((own.NotAllowed, CannotRelease)):
                step()
        self.send(5, new)
        self.assertEqual([row["number"] for row in self.tool.lists.on("L-270105")], [new])

    def test_only_the_payments_manager_and_only_such_a_payment(self):
        old, waits = self.tax(), self.approve("FW2001", 1000)
        self.assertRaises(own.NotAllowed, self.again, old)  # it only waits for its approval
        self.refuse(4, old)
        self.assertRaises(own.NotAllowed, self.again, waits)
        self.assertRaises(own.NotAllowed, self.again, "F-0099")
        for name in ("headfinance", "teamleader", "headcompliance"):
            self.sign_in(name).post(f"/payments/{old}/again")
        self.assertEqual(len(self.ours()), 1)

    def test_the_fixed_payee_as_it_is_today(self):
        old = self.tax()
        self.refuse(4, old)
        self.tool.payees.ask_change("hmrc", "ZZ-00-08", "30000002", "payments", own.PM, self.now)
        self.tool.payees.agree("hmrc", "headfinance", own.HF, self.now)
        new = self.payment(self.again(old))
        self.assertEqual((self.payment(old)["account_number"], new["account_number"]), ("30000001", "30000002"))

    def test_a_large_payment_needs_both_people_again(self):
        old = self.tax(30000)
        self.refuse(4, old)
        self.assertEqual(own.still_needed(self.payment(self.again(old))), [own.HF, own.PM])


    def january(self):
        self.charges(1000)
        self.mornings(5)
        return self.ours(own.CHARGES)[0]["number"]

    def february(self, pounds=500):
        self.go("2027-02-01 12:00")
        self.charges(pounds)
        self.mornings(2, month=2)

    def finish(self):
        self.send(2, *[row["number"] for row in self.ours(own.CHARGES) if row["state"] == p.NEEDS_APPROVAL], month=2)
        self.mornings(3, month=2)
        self.assertEqual(self.core.pots("2027-02-03")["charges"], 0)

    def test_charges_that_still_wait_are_not_in_the_next_sum(self):
        january = self.january()
        self.refuse(5, january)
        waits = self.again(january)
        self.february()
        self.assertEqual([row["amount"] for row in self.ours(own.CHARGES)], [pence(1000), pence(1000), pence(500)])
        steps = self.tool.own.sum_of(self.ours(own.CHARGES)[-1]["number"])["steps"]
        self.assertEqual((sum(amount for _, amount in steps), steps[-1]), (pence(500), [f"Already in {waits}", -pence(1000)]))
        self.finish()

    def test_the_first_payment_still_waits_for_its_approval(self):
        self.january()
        self.february()
        self.assertEqual([row["amount"] for row in self.ours(own.CHARGES)], [pence(1000), pence(500)])
        self.finish()

    def test_refused_charges_are_in_the_next_payment(self):
        january = self.january()
        self.refuse(5, january)
        self.assertIn(AGAIN, self.page("payments", f"/payments/{january}"))
        self.february()
        together = self.ours(own.CHARGES)[-1]
        self.assertEqual([row["amount"] for row in self.ours(own.CHARGES)], [pence(1000), pence(1500)])
        self.assertNotIn(AGAIN, self.page("payments", f"/payments/{january}") + self.page("payments", "/"))
        self.assertIn(f"Next payment {together['number']}", self.page("payments", f"/payments/{january}"))
        self.assertEqual(self.again(january), together["number"])
        self.assertEqual(len(self.ours(own.CHARGES)), 2)
        self.finish()

    def test_charges_that_came_back_are_not_in_the_next_payment(self):
        """Core admin's pot does not have them any more."""
        january = self.january()
        self.bring_back(5, january, comes_on=6)
        self.mornings(6)
        self.february()
        self.assertEqual([row["amount"] for row in self.ours(own.CHARGES)], [pence(1000), pence(500)])
        self.again(january)
        self.finish()

    def test_refused_charges_and_nothing_left_to_pay(self):
        """In February we gave back as much as January's charges, so nobody pays anything."""
        january = self.january()
        self.refuse(5, january)
        self.february(-1000)
        self.assertEqual(len(self.ours(own.CHARGES)), 1)
        self.assertNotIn(AGAIN, self.page("payments", f"/payments/{january}") + self.page("payments", "/"))
        self.assertRaises(own.NotAllowed, self.again, january)

    # The top-up that comes back is below

    def charges_come_back(self):
        """They are sent on 5 January, and are back on 6 January."""
        self.charges()
        self.mornings(5)
        number = self.ours(own.CHARGES)[0]["number"]
        self.bring_back(5, number, comes_on=6)
        self.mornings(6)
        return number

    def test_both_lines_of_the_return_are_recognised(self):
        number = self.charges_come_back()
        self.mornings(7, 8)
        lines = self.tool.matching.lines("payment = ? AND day = '2027-01-06'", [number])
        self.assertEqual([(line["account"], line["way"], line["pence"], line["step"]) for line in lines], [(p.CLIENTS_MONEY, "In", 248174, "Came back"), (p.FERNHAVEN, "Out", 248174, "Came back")])
        self.assertEqual(self.tool.differences.open_ones(kind=d.NOT_OURS), [])

    def test_the_same_line_twice_stops_all_sending(self):
        number, clients = self.charges_come_back(), self.tool.payees.get("clients")
        self.bank_writes(lambda lines: [*lines, ["FERNHAVEN", "2027-01-06", "Out", "2481.74", clients["name"], clients["sort_code"], clients["account_number"], f"FERNHAVEN {number}", CLOSED]])
        self.go("2027-01-07 08:05")
        lines = self.tool.matching.lines("account = ? AND way = 'Out' AND day = '2027-01-06'", [p.FERNHAVEN])
        self.assertEqual([line["step"] for line in lines], ["Came back", "Difference"])
        self.assertEqual([(row["kind"], row["line"], row["effect"]) for row in self.tool.differences.open_ones(account=p.FERNHAVEN)], [(d.NOT_OURS, lines[1]["line"], -248174)])
        self.assertIsNotNone(self.tool.stops.now())
        self.assertEqual(self.gaps(), [0, -248174])

    def test_the_rest_of_the_charges_comes_back(self):
        self.charges()
        self.mornings(5)
        first = self.ours(own.CHARGES)[0]["number"]
        self.plan("Another amount", payment=first, pounds="2000.00")
        self.send(5, first)
        self.go("2027-01-06 08:05")
        found = self.tool.differences.open_ones(kind=d.OTHER_AMOUNT, account=p.CLIENTS_MONEY)[0]
        self.tool.differences.decide(found["number"], d.REST_BY_US, "payments", own.PM, self.now)
        rest = self.ours(own.CHARGES)[-1]
        self.assertEqual(rest["amount"], pence("481.74"))
        self.bring_back(6, rest["number"], comes_on=7)
        self.mornings(7, 8)
        parts = self.tool.balance.last()["parts"]  # 1,000.00 pounds of an unknown sender wait since December
        self.assertEqual((parts[WAITING], parts["Fernhaven's charges"], parts.get(STILL_TO_PAY, 0)), (pence("1481.74"), 0, 0))
        self.send(8, self.again(rest["number"]))
        self.mornings(11, 12)
        self.assertEqual((self.states(own.CHARGES), self.back_differences()), ([p.SENT, p.CAME_BACK, p.SENT], []))

    # A top-up has no button

    def missing(self):
        """The bank took a charge of 12 pounds on 4 January, so Fernhaven adds 12 pounds."""
        self.plan("A charge", day="2027-01-04", pounds="12.00")
        self.go("2027-01-05 08:05")
        return self.ours(own.TOP_UP)[0]["number"]

    def test_a_refused_top_up_is_prepared_again_by_the_tool(self):
        first = self.missing()
        self.refuse(5, first)
        self.assertEqual((self.states(own.TOP_UP), self.ours(own.TOP_UP)[-1]["approvals"]), ([p.REFUSED, p.NEEDS_APPROVAL], []))
        self.assertNotIn(AGAIN, self.page("payments", f"/payments/{first}") + self.page("payments", "/"))
        self.assertIn("Approve F-0002", self.page("headfinance", "/"))
        self.send(6, self.ours(own.TOP_UP)[-1]["number"])
        self.go("2027-01-07 08:05")
        self.assertEqual((self.states(own.TOP_UP), self.tool.balance.top_up_there("2027-01-07")), ([p.REFUSED, p.SENT], 1200))

    def gaps(self):
        return [self.tool.balance.last(account)["gap"] for account in (p.CLIENTS_MONEY, p.FERNHAVEN)]

    def test_a_top_up_that_came_back_is_prepared_again_by_the_tool(self):
        first = self.missing()
        self.bring_back(5, first, comes_on=6)
        self.go("2027-01-06 08:05")
        self.assertEqual((self.gaps(), self.states(own.TOP_UP)), ([-1200, 0], [p.SENT]))
        self.go("2027-01-07 08:05")
        self.assertIsNone(self.tool.stops.now())
        self.assertEqual((self.gaps(), self.states(own.TOP_UP), self.back_differences()), ([-1200, 0], [p.CAME_BACK, p.NEEDS_APPROVAL], []))
        self.assertNotIn(AGAIN, self.page("payments", f"/payments/{first}") + self.page("payments", "/"))
        self.send(7, self.ours(own.TOP_UP)[-1]["number"])
        self.go("2027-01-08 08:05")
        self.assertIsNone(self.tool.stops.now())
        self.assertEqual((self.gaps(), self.states(own.TOP_UP), self.tool.balance.top_up_there("2027-01-08")), ([-1200, 0], [p.CAME_BACK, p.SENT], 1200))

    def test_the_bank_takes_a_returned_top_up_out_twice(self):
        """The second time it is money that left without us."""
        first, fernhaven = self.missing(), self.tool.payees.get("fernhaven")
        self.bring_back(5, first, comes_on=6)
        self.plan("A payment of its own", day="2027-01-07", pounds="12.00", name=fernhaven["name"], sort_code=fernhaven["sort_code"], account_number=fernhaven["account_number"], reference=f"FERNHAVEN {first}")
        self.go("2027-01-07 08:05")
        self.assertIsNone(self.tool.stops.now())
        self.go("2027-01-08 08:05")
        self.assertEqual(len(self.tool.differences.open_ones(kind=d.NOT_OURS)), 1)

    def test_a_top_up_that_is_taken_back_comes_back(self):
        """The bank gave its charge back, so Fernhaven takes the 12 pounds back. This payment returns, and the tool prepares it again."""
        self.send(5, self.missing())
        self.plan("Money from a sender", day="2027-01-05", pounds="12.00", name="Bank", sort_code=self.tool.payees.get("clients")["sort_code"], account_number="00000000", reference="BANK CHARGE BACK")
        self.mornings(6)
        self.bring_back(6, self.ours(own.TAKE_BACK)[0]["number"], comes_on=7)
        self.mornings(7, 8)
        self.assertEqual((self.states(own.TAKE_BACK), self.back_differences(), self.tool.balance.top_up_there("2027-01-08")), ([p.CAME_BACK, p.NEEDS_APPROVAL], [], 1200))
        self.send(8, self.ours(own.TAKE_BACK)[-1]["number"])
        self.mornings(11)
        self.assertEqual((self.states(own.TAKE_BACK), self.tool.balance.top_up_there("2027-01-11")), ([p.CAME_BACK, p.SENT], 0))

    def test_after_the_click_the_difference_says_what_it_waits_for(self):
        first = self.tax()
        self.bring_back(4, first, comes_on=5)
        self.mornings(5, 6)
        number = self.back_differences()[0]["number"]
        self.assertIn(AGAIN, self.page("payments", f"/differences/{number}"))
        self.again(first)
        page = self.page("payments", f"/differences/{number}")
        self.assertIn("This closes when that one is sent.", page)
        self.assertNotIn(AGAIN, page)


if __name__ == "__main__":
    unittest.main()
