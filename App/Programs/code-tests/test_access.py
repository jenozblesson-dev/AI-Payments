"""Each person sees the payments that this person may see, with the stand-in for core admin."""
import unittest

from helpers import AppTest, words

FULL = "10261327"  # the bank account of Priya Nambiar
NOT_FOUND = "I can't find this in the records you can open."
EVERYONE = {"payments", "headfinance", "headservice", "service", "newjoiner", "teamleader", "clientcare", "headcompliance", "mlro", "senioraml", "amlanalyst",
            "handler1", "handler2", "complaints", "dpo", "newbusiness", "headnewbusiness", "analyst", "marketing", "admin"}
NO_CLIENT_DATA = {"analyst", "marketing", "admin"}


class AccessTest(AppTest):
    DAYS = None

    def setUp(self):
        super().setUp()
        self.tool.run()

    def test_the_four_payments_of_monday_morning_are_there(self):
        found = [(row["number"], row["client_id"], row["amount"], row["tax"], row["same_day"]) for row in self.tool.payments.all()]
        self.assertEqual(found, [("P-0001", "FW2001", 250000, 0, 0), ("P-0002", "FW2003", 3000000, 0, 0), ("P-0003", "FW1021", 400000, 0, 1), ("P-0004", "FW1009", 804733, 195267, 0)])
        self.assertEqual(sum(row[2] for row in found), 4454733)

    def test_who_sees_what_about_one_payment(self):
        """Group D: the progress. U: amount and approvals. Q: the last 4 digits. The full number is on no first page."""
        for name in EVERYONE - {"dpo"}:
            page, one = words(self.sign_in(name).get("/payments")), words(self.sign_in(name).get("/payments/P-0001"))
            with self.subTest(name):
                self.assertEqual("Priya Nambiar" in page, name not in NO_CLIENT_DATA)
                self.assertEqual("Priya Nambiar" in one, name not in NO_CLIENT_DATA)
                sees_amounts = name in {"payments", "headfinance", "headcompliance", "mlro", "senioraml", "amlanalyst"}
                self.assertEqual("2,500.00" in page + one, sees_amounts)
                self.assertEqual("teamleader" in one.replace("Customer Services team leader", ""), sees_amounts)
                self.assertEqual("ending 1327" in one, name in {"payments", "headfinance", "mlro", "senioraml", "amlanalyst", "service", "newjoiner", "teamleader", "clientcare", "headservice"})
                self.assertNotIn(FULL, page + one)

    def test_only_the_payments_manager_opens_a_full_number_and_it_is_recorded(self):
        for name in EVERYONE:
            page = self.sign_in(name).post("/payments/P-0001/full-account")
            self.assertEqual(FULL in page.text, name == "payments", name)
        entries = self.tool.record.entries("P-0001", "Full account number opened")
        self.assertEqual([entry["who"] for entry in entries], ["payments"])

    def test_the_data_protection_officer_sees_one_person_at_a_time(self):
        browser = self.sign_in("dpo")
        self.assertIn("one client at a time", words(browser.get("/payments")))
        self.assertIn("one client at a time", words(browser.get("/payments?find=a")))
        page = words(browser.get("/payments?find=Nambiar"))
        self.assertIn("Priya Nambiar", page)
        self.assertNotIn("Kinloch", page)

    def test_an_unknown_payment_looks_the_same_as_a_hidden_one(self):
        self.assertIn(NOT_FOUND, words(self.sign_in("payments").get("/payments/P-9999")))

    def test_every_page_says_that_it_is_made_up(self):
        for address in ("/", "/payments", "/payments/P-0001"):
            self.assertIn("Made-up company, data and bank. Personal project.", words(self.sign_in("payments").get(address)))


if __name__ == "__main__":
    unittest.main()
