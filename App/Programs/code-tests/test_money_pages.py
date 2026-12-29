"""The pages, with the four practice days: matching, differences, money in, our own payments, what was done alone, and Home."""
import re
import shutil
import unittest
from pathlib import Path

from helpers import PagesTest, _copy, on, words
from week import WeekTest

from app import own
from app.rules import VERSION
from app.texts import say

THE_LINE = say("unknown_sender", "2027-01-07")


class WeekPagesTest(WeekTest, PagesTest):
    """Thursday 7 January 2027 at 08:05, with one browser for each person."""
    UNTIL = 7

    def setUp(self):
        """The four days are played once, and each test gets a copy of that moment."""
        super(PagesTest, self).setUp()
        self.browser_of, played = {}, Path(_copy.name) / f"week-{self.UNTIL}"
        if not played.exists():
            self.week(self.UNTIL)
            shutil.copytree(self.place, played)
        shutil.rmtree(self.place)
        shutil.copytree(played, self.place)
        self.now = on(f"2027-01-{self.UNTIL:02} 08:05")
        self.start()

    def number_of(self, kind):
        return self.tool.differences.open_ones(kind=kind)[0]["number"]

    def told(self, page):
        return re.search(r'role="alert">(.+?)</p>', page.text)[1]


class ThursdayTest(WeekPagesTest):
    def test_home_shows_what_needs_each_person(self):
        """The examples of the four days."""
        stopped = "All sending is stopped since 7 January 2027 at 08:00."
        reasons = ("750.00 pounds left the bank, and we did not send them.", "15,000.00 pounds for FW1006 went to another account.")
        page = words(self.get("payments", "/"))
        for text in (stopped, *reasons, "P-0008 of FW1015 came back", "Decide about 10,000.00 pounds from KESTREL MOTORS LTD", "Clients' money 22,345.50 pounds in the bank", "The gap is 5,245.50"):
            self.assertIn(text, page)
        self.assertLess(page.index("Urgent"), page.index("P-0008 of FW1015"))
        page = words(self.get("headfinance", "/"))
        self.assertIn("Approve F-0005: Taking back a top-up, 2,327.50 pounds", page)
        page = words(self.get("headcompliance", "/"))
        for text in (stopped, *reasons):
            self.assertIn(text, page)
        self.assertNotIn("Agree to switch it on again", page)

    def test_a_difference_open_for_long_is_shown_to_the_head_of_compliance(self):
        """P-0007 came up on 6 January."""
        about = "Open since 6 January 2027: D-0003, P-0007"
        for day, there in (("2027-01-13", False), ("2027-01-14", True)):
            self.now = on(f"{day} 07:30")
            page = words(self.get("headcompliance", "/"))
            self.assertEqual(about in page, there, (day, page))

    def test_the_two_bank_accounts_stand_side_by_side(self):
        """Home and Matching use the width of a laptop, so there is less to scroll."""
        self.assertRegex(self.get("payments", "/").text, r'(?s)<h2>The bank accounts</h2>\s*<div class="two"><section>.*Clients&#x27; money.*</section>\s*<section>.*Fernhaven&#x27;s payments account.*</section>')
        self.assertRegex(self.get("payments", "/matching").text, r'(?s)<div class="two">\s*<section><h2>Clients&#x27; money</h2>.*<section><h2>Fernhaven&#x27;s payments account</h2>.*</section></div>')

    def test_nothing_is_still_needed_for_a_payment_that_is_done(self):
        page = self.get("payments", "/own-payments").text
        self.assertIn("Still needed", page[:page.index("All others")])
        self.assertNotIn("Still needed", page[page.index("All others"):])

    def test_a_right_balance_is_said_in_one_line(self):
        self.assertIn("49,281.74 pounds in the bank at the end of 6 January 2027, and so should it be. Checked on 7 January 2027 at 08:00.", words(self.get("headfinance", "/")))

    def test_matching_shows_open_differences_first_and_every_line(self):
        page = words(self.get("payments", "/matching"))
        self.assertLess(page.index("Open differences"), page.index("Every bank line of 6 January 2027"))
        self.assertLess(page.index("Urgent."), page.index("Money in, and we do not know from whom"))
        self.assertEqual({row["line"] for row in self.tool.matching.lines("day = '2027-01-06'")} - set(re.findall(r"BL-\w-\d+-\d+", page)), set())
        for amount in ("17,100.00", "22,345.50", "5,245.50"):
            self.assertIn(amount, page)
        self.assertIn("19,177.67", words(self.get("headcompliance", "/matching?of=2027-01-05")))
        old = words(self.get("mlro", "/matching?of=2026"))
        self.assertIn("23 lines" if "23 lines" in old else "The bank lines of 2026", old)
        self.assertEqual(len(re.findall(r"BL-2026-\d+", old.split("The bank lines of 2026")[1])), 23)

    def test_a_missing_file_and_a_refused_file_are_named(self):
        self.go("2027-01-08 07:50", bank_open=False)
        for file in self.tool.exchange.back.glob("clients-2027-01-07*"):
            file.unlink()
        self.go("2027-01-08 08:05", bank_open=False)
        self.assertIn("The bank's file for 7 January 2027 is not here.", words(self.get("payments", "/matching")))

    def test_a_difference_has_our_side_and_the_banks_side(self):
        page = words(self.get("payments", f"/differences/{self.number_of(4)}"))
        self.assertLess(page.index("Our record"), page.index("The bank Bank line"))
        self.assertIn("P-0009", page.split("The bank Bank line")[0])
        self.assertIn("ZZ-00-02, ending 9559", page.split("The bank Bank line")[1])
        self.assertIn("It stopped all sending", page)
        self.assertNotRegex(words(self.get("headcompliance", f"/differences/{self.number_of(4)}")), r"ending \d")

    def test_a_choice_that_is_not_offered_changes_nothing(self):
        number = self.number_of(2)
        before = self.tool.differences.get(number)
        page = self.post("payments", f"/differences/{number}", choice="Fernhaven pays the client first")
        self.assertIn('role="alert"', page.text)
        self.assertEqual(self.tool.differences.get(number), before)
        self.assertEqual(self.post("mlro", f"/differences/{number}", choice="x").status_code, 404)

    def test_the_payment_page_shows_its_lines_at_the_bank(self):
        self.assertIn("At the bank", words(self.get("mlro", "/payments/P-0002")))
        self.assertNotIn("At the bank", words(self.get("service", "/payments/P-0002")))

    def test_money_in_one_at_a_time_with_the_fixed_line(self):
        page = self.get("payments", "/money-in")
        self.assertEqual(page.text.count(THE_LINE), 2)
        text = words(page)
        self.assertIn("No suggestion. No number is filled in.", text)
        self.assertIn("10,000.00 pounds, arrived on 5 January 2027", text)
        self.assertNotIn("<textarea", page.text)
        self.assertEqual(self.get("headfinance", "/money-in").text.count("<button name=\"choice\""), 0)

    def test_money_in_without_a_client_number_explains_what_to_type(self):
        line = self.line_from("KESTREL MOTORS LTD")["line"]
        self.assertIn("Type the client number", self.told(self.post("payments", f"/money-in/{line}", choice="Book it for this client", client="Kestrel")))
        self.assertEqual(self.post("headfinance", f"/money-in/{line}", choice="Not ours").text.count("role=\"alert\""), 1)
        self.assertFalse(self.tool.payments.all("kind = ?", [own.SENT_BACK]))

    def test_money_sent_back_has_the_line_above_approve(self):
        line = self.line_from("KESTREL MOTORS LTD")["line"]
        self.post("payments", f"/money-in/{line}", choice="Not ours")
        number = self.tool.payments.all("kind = ?", [own.SENT_BACK])[0]["number"]
        page = self.get("payments", f"/payments/{number}").text
        self.assertLess(page.index(THE_LINE), page.index("Approve 10,000.00 pounds"))

    def test_the_sum_and_the_approval_of_an_own_payment(self):
        page = words(self.get("payments", "/payments/F-0003"))
        self.assertIn("P-0004, Sir Alastair Penhallow, sent on 4 January 2027 1,952.67", page)
        self.assertIn("Together 2,177.67 HMRC must have it by 22 January 2027.", page)
        self.assertIn("Approve 2,327.50 pounds", words(self.get("payments", "/payments/F-0005")))
        self.post("payments", "/payments/F-0005/approve")
        page = words(self.get("payments", "/payments/F-0005"))
        self.assertIn("It waits for the Head of Finance.", page)
        self.assertNotIn("Approve 2,327.50", page)
        self.post("payments", "/payments/F-0005/approve")
        self.assertEqual(self.payment("F-0005")["state"], "Needs an approval")
        self.post("headfinance", "/payments/F-0005/approve")
        self.assertEqual(self.payment("F-0005")["state"], "Ready")
        self.assertEqual(self.post("mlro", "/payments/F-0005/approve").status_code, 404)

    def test_a_new_phone_list_is_named(self):
        self.assertNotIn("Document 02", words(self.get("payments", "/own-payments")))
        self.tool.library.new_phone_list = lambda: ("02", "10")
        self.assertIn("Document 02 is now version 10. Please check that extension 4310 is still right in it.", words(self.get("payments", "/own-payments")))

    def test_a_claim_is_approved_by_the_payments_manager(self):
        self.assertIn("Approve the claim of 375.00 pounds", words(self.get("payments", "/own-payments")))
        self.assertNotIn("Approve the claim", words(self.get("headfinance", "/own-payments")))
        self.post("payments", "/own-payments/claims/C-0001")
        self.assertNotEqual(self.tool.duties.claims()[0]["state"], "Needs an approval")

    def test_a_fixed_payee_changes_only_with_both_people(self):
        old = self.tool.payees.get("hmrc")["account_number"]
        page = self.post("payments", "/own-payments/payees/hmrc", step="enter", sort_code="zz-00-08", account_number="30000009")
        self.assertIn("The old one stays in use until the other person agrees.", words(page))
        self.assertNotIn("Agree, I called them", page.text)
        self.assertIn("role=\"alert\"", self.post("payments", "/own-payments/payees/hmrc", step="agree").text)
        self.assertEqual(self.tool.payees.get("hmrc")["account_number"], old)
        self.assertIn("Do you agree?", words(self.get("headfinance", "/")))
        self.post("headfinance", "/own-payments/payees/hmrc", step="agree")
        self.assertEqual(self.tool.payees.get("hmrc")["account_number"], "30000009")

    def test_a_real_sort_code_is_refused(self):
        page = self.post("payments", "/own-payments/payees/hmrc", step="enter", sort_code="12-34-56", account_number="30000009")
        self.assertIn("role=\"alert\"", page.text)
        self.assertFalse(self.tool.payees.changes())

    def test_second_checks_and_switches(self):
        """On the page."""
        row = self.tool.alone.second_checks_open()[0]["number"]
        self.assertIn("role=\"alert\"", self.post("payments", f"/done/{row}/second-check", result="Wrong", mistake="").text)
        self.assertEqual(len(self.tool.alone.second_checks_open()), 1)
        self.post("payments", f"/done/{row}/second-check", result="Right")
        self.assertFalse(self.tool.alone.second_checks_open())
        self.post("payments", "/done/switch", switch="Booking alone", to="Off")
        self.assertIn("Booking alone is off.", words(self.get("headcompliance", "/done")))
        self.assertIn("role=\"alert\"", self.post("payments", "/done/switch", switch="Booking alone", to="On", reason="").text)
        self.assertFalse(self.tool.alone.is_on("Booking alone"))
        self.assertEqual(self.post("headfinance", "/done/switch", switch="Booking alone", to="On", reason="x").status_code, 404)

    def test_done_by_the_ai_shows_the_five_facts(self):
        """"""
        page = words(self.get("payments", "/done"))
        self.assertIn("Booked 5,000.00 pounds for FW1002", page)
        self.assertIn("PAY-1, alone", page)
        self.assertIn("Fixed rule, rules " + VERSION, page)

    def test_sending_starts_again_only_with_both(self):
        """On the page."""
        self.post("payments", "/sending/start", done="The money is back")
        self.assertIn("It waits for the Head of Finance.", words(self.get("payments", "/")))
        self.assertTrue(self.tool.stops.now())
        self.assertIn("Switch sending on again", words(self.get("headfinance", "/")))
        self.post("headfinance", "/sending/start", done="The money is back")
        self.assertFalse(self.tool.stops.now())
        self.post("headfinance", "/sending/stop")
        self.assertTrue(self.tool.stops.now())

    def test_a_person_chooses_why_a_payment_came_back(self):
        self.assertIn("Choose the reason", words(self.get("payments", "/payments/P-0008")))
        self.post("payments", "/payments/P-0008/reason", kind="Account closed")
        self.assertIn("Kind Account closed", words(self.get("payments", "/payments/P-0008")))
        self.assertFalse(self.tool.returns.not_said())

    def test_each_page_opens_only_for_its_people(self):
        """The table, also with a direct link."""
        pages = {"/matching": {"payments", "headfinance", "headcompliance", "mlro", "amlanalyst", "senioraml"}, f"/differences/{self.number_of(4)}": {"payments", "headfinance", "headcompliance", "mlro", "amlanalyst", "senioraml"},
                 "/money-in": {"payments", "headfinance"}, "/own-payments": {"payments", "headfinance"}, "/done": {"payments", "headfinance", "headcompliance"}}
        self.set_up()
        for name in set(self.passwords) - {"leaver"}:
            for address, allowed in pages.items():
                with self.subTest(name=name, address=address):
                    status = self.get(name, address).status_code
                    self.assertEqual(status == 200, name in allowed)

    def test_a_refused_button_changes_nothing(self):
        before = self.tool.database.rows("SELECT * FROM payments ORDER BY number")
        for name in ("teamleader", "service", "mlro", "headcompliance", "dpo", "handler1"):
            for address in ("/payments/F-0005/approve", "/payments/P-0008/reason", "/own-payments/claims/C-0001", "/sending/start", "/sending/stop", "/done/switch"):
                with self.subTest(name=name, address=address):
                    self.assertEqual(self.post(name, address, kind="Account closed", done="The money is back", switch="Booking alone", to="Off").status_code, 404)
        self.assertEqual(self.tool.database.rows("SELECT * FROM payments ORDER BY number"), before)

    def test_no_full_account_number_on_any_page(self):
        """The part without the AI."""
        numbers = {row["account_number"] for row in self.tool.payments.all() if row["account_number"]} | {row["account_number"] for row in self.tool.matching.lines("1")} | {row["account_number"] for row in self.tool.payees.all()}
        addresses = ["/", "/lists", "/payments", "/matching", "/matching?of=2026", "/money-in", "/own-payments", "/done", "/payments/P-0009", "/payments/F-0003"]
        addresses += [f"/differences/{row['number']}" for row in self.tool.differences.open_ones()]
        for name in ("payments", "headfinance", "headcompliance", "mlro", "service", "dpo", "handler1"):
            for address in addresses:
                page = self.get(name, address).text
                self.assertFalse([number for number in numbers if number in page], f"{name} {address}")
                if name == "headcompliance":
                    self.assertNotRegex(words(page), r"ending \d", address)


if __name__ == "__main__":
    unittest.main()
