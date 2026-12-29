"""The pages: decisions, today's list and the release."""
import re
import unittest

from helpers import PagesTest, words


class ListPagesTest(PagesTest):
    def test_example_1_the_four_payments_of_monday(self):
        page = words(self.get("payments", "/lists"))
        self.assertIn("4 payments, 44,547.33 pounds. Same-day: Brackenfold Joinery Ltd. 2 payments go to a bank account for the first time. Nothing is unusual.", page)
        self.assertIn("Release 4 payments, 44,547.33 pounds", page)
        done = words(self.post("payments", "/lists/L-270104/release", seen=self.seen()))
        self.assertIn("Released by payments on 4 January 2027 at 13:10", done)
        self.go("2027-01-04 13:12")
        self.assertIn("The bank accepted everything.", words(self.get("payments", "/lists")))
        self.assertIn("Sent on 4 January 2027", words(self.get("service", "/payments/P-0002")))

    def test_only_two_people_can_release(self):
        """The direct link too, and the try is in the record."""
        for name in ("teamleader", "service", "headcompliance", "mlro", "handler1", "dpo", "newbusiness"):
            with self.subTest(name):
                self.assertEqual(self.get(name, "/lists/L-270104/release").status_code, 404)
                self.assertEqual(self.post(name, "/lists/L-270104/release", seen="x").status_code, 404)
                self.assertEqual(len([e for e in self.tool.record.entries(what="Refused: a page of the day's list") if e["who"] == name]), 2)
        self.assertEqual(list(self.tool.exchange.to.glob("list-*")), [])

    def test_the_old_page_cannot_release_a_changed_list(self):
        """The words are the same for a stop and for a cancelled payment."""
        seen, told = self.seen(), []
        self.core.stop_client("FW2001")
        told.append(re.search(r'role="alert">(.+?)</p>', self.post("payments", "/lists/L-270104/release", seen=seen).text)[1])
        seen = self.seen()
        self.core.cancel("P-0002", self.now)
        told.append(re.search(r'role="alert">(.+?)</p>', self.post("payments", "/lists/L-270104/release", seen=seen).text)[1])
        self.assertEqual(told, ["The list has changed. Please look again."] * 2)
        self.assertEqual(list(self.tool.exchange.to.glob("list-*")), [])

    def test_the_button_shows_the_amount_after_one_was_taken_off(self):
        self.post("payments", "/lists/L-270104/take-off", payment="P-0002")
        page = words(self.get("payments", "/lists"))
        self.assertIn("Release 3 payments, 14,547.33 pounds", page)
        self.assertIn("Put P-0002 back", page)

    def test_the_head_of_finance_after_14_30(self):
        self.assertIn("after 14:30", words(self.get("headfinance", "/lists")))
        self.assertEqual(self.post("headfinance", "/lists/L-270104/release", seen="x").status_code, 403)
        self.go("2027-01-04 14:31")
        self.assertIn("Today's list is not released yet", words(self.get("headfinance", "/")))
        self.post("headfinance", "/lists/L-270104/release", seen=self.seen("headfinance"))
        self.assertEqual(self.tool.lists.get("L-270104")["released_by"], "headfinance")

    def test_the_payments_manager_decides_about_an_unusual_payment(self):
        number = self.approve("FW1015", 3000)
        self.go()
        self.assertIn("Your decision", words(self.get("payments", f"/payments/{number}")))
        self.assertNotIn("Your decision", words(self.get("headfinance", f"/payments/{number}")))
        self.assertEqual(self.post("headfinance", f"/payments/{number}/decide", choice="Send it", how="The bank confirmed it").status_code, 404)
        page = words(self.post("payments", f"/payments/{number}/decide", choice="Send it", how="Only the spelling is different"))
        self.assertIn("State Ready", page)
        self.assertIn("payments Send it Only the spelling is different", page)

    def test_an_approval_that_is_missing_cannot_be_given_here(self):
        """"""
        missing = self.approve("FW1022", "25000.01")
        other = self.approve("FW1021", 4100)
        self.core.change_line(other, account_number="10150416")
        self.go()
        for number, told in ((missing, "It is given in policy admin."), (other, "The payment cannot be sent.")):
            page = self.get("payments", f"/payments/{number}")
            self.assertIn(told, words(page))
            self.assertFalse("Approve</button>" in page.text or "Send it" in page.text)

    def test_a_first_payment_to_an_account_is_named(self):
        self.assertIn("First payment to this account P-0002 , Morag Kinloch, FW2003, ending 7165", words(self.get("payments", "/lists")))

    def test_no_full_account_number_on_a_page(self):
        numbers = [row["account_number"] for row in self.tool.payments.all()]
        for name in ("payments", "headfinance", "headcompliance", "mlro", "service"):
            for address in ("/", "/lists", "/payments", "/payments/P-0001"):
                page = self.get(name, address).text
                self.assertFalse([number for number in numbers if number in page], f"{name} {address}")
        self.assertNotRegex(words(self.get("headcompliance", "/lists")), r"ending \d")

    def test_core_admin_is_away(self):
        self.core.set("away", "yes")
        self.assertIn("Policy admin cannot be reached. Nothing is sent until it is back.", words(self.get("payments", "/lists")))


if __name__ == "__main__":
    unittest.main()
