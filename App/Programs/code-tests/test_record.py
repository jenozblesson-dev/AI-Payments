"""The record is complete, a change made outside the tool is named, and every page works with the keyboard only."""
import re
import sqlite3
import unittest
from contextlib import closing

from helpers import PagesTest, words

from app import record_pages


class RecordPageTest(PagesTest):
    def record(self, query="", name="headcompliance"):
        return words(self.get(name, f"/record{query}"))

    def test_every_step_of_a_payment_with_both_approvals(self):
        """P-0002 is the payment with two approvals."""
        self.post("payments", "/payments/P-0002/full-account")
        self.post("payments", f"/lists/{self.tool.lists.of_day(self.now.date())['number']}/release", seen=self.seen())
        self.go("2027-01-05 08:05")
        page = self.record("?about=P-0002")
        for part in ("Payment arrived", "teamleader, Customer Services team leader", "payments, Payments Manager", "Checked: Ready", "List closed", "Full account number opened", "List released", "Accepted, so it is sent",
                     "Bank line placed", "FW2003", "Company documents: 02 version 9", "11 version 4"):
            self.assertIn(part, page)
        self.assertNotIn("P-0001 ", page.split("The record")[-1].replace("P-0001, P-0002", ""))
        self.assertLess(page.index("Accepted, so it is sent"), page.index("Payment arrived"))

    def test_it_can_be_searched(self):
        self.assertIn("Payment arrived", self.record("?about=fw2001"))
        self.assertNotIn("P-0002 ", self.record("?about=FW2001").replace("P-0001, P-0002", ""))
        self.assertIn("No entries.", self.record("?about=P-9999"))
        self.assertIn("No entries.", self.record("?about=%25"))
        self.assertIn("No entries.", self.record("?day=2027-01-03"))
        self.assertIn("No entries.", self.record("?day=nonsense&start=-5"))
        self.assertIn("No entries.", self.record(f"?start={10 ** 30}"))
        self.assertNotIn("Payment arrived", self.record("?who=payments"))
        self.assertIn("Payment arrived", self.record("?day=2027-01-04"))

    def test_a_long_record_has_pages(self):
        with self.tool.database.change() as db:
            for n in range(record_pages.ON_A_PAGE + 5):
                self.tool.record.add(db, self.now, "The tool", f"Test {n}")
        self.assertIn("Older entries", self.record())
        self.assertNotIn("Newer entries", self.record())
        older = self.record(f"?start={record_pages.ON_A_PAGE}")
        self.assertIn("Newer entries", older)
        self.assertIn("Test 4 ", older)

    def test_an_entry_changed_outside_the_tool(self):
        self.assertIn("No entry was changed outside the tool.", self.record())
        with closing(sqlite3.connect(self.tool.database.file)) as db:
            db.execute("DROP TRIGGER record_no_change")
            db.execute("UPDATE record SET who = 'somebody' WHERE row = 3")
            db.commit()
        page = self.record()
        self.assertIn("The record was changed outside the tool. The first entry affected is number 3", page)
        self.assertNotIn("No entry was changed", page)

    def delete_outside(self, entries, *more):
        """Deletes the last entries outside the tool. Gives the number of the first one that is gone."""
        with closing(sqlite3.connect(self.tool.database.file)) as db:
            last = db.execute("SELECT MAX(row) FROM record").fetchone()[0]
            db.execute("DROP TRIGGER record_no_delete")
            db.execute("DELETE FROM record WHERE row > ?", [last - entries])
            for order in more:
                db.execute(order)
            db.commit()
        return last - entries + 1

    def write_one(self):
        with self.tool.database.change() as db:
            self.tool.record.add(db, self.now, "The tool", "Test")

    def test_deleted_last_entries_stay_noticed_after_a_new_one(self):
        """The next entry gets a number of its own, so the gap stays."""
        for entries in (1, 3):
            with self.subTest(entries):
                gone = self.delete_outside(entries)
                self.assertIn(f"The first entry affected is number {gone}", self.record())
                self.write_one()
                self.assertIn(f"The first entry affected is number {gone + entries}", self.record())
                self.setUp()

    def test_a_deleted_entry_is_noticed_after_a_restart(self):
        for middle in (False, True):
            with self.subTest(middle=middle):
                if middle:
                    self.delete_outside(0, "DELETE FROM record WHERE row = 3")
                    gone = after = 4
                else:
                    gone = self.delete_outside(1)
                    after = gone + 1
                self.start()
                self.browser_of = {}
                self.assertIn(f"The first entry affected is number {gone}", self.record())
                self.write_one()
                self.assertIn(f"The first entry affected is number {after}", self.record())
                self.setUp()

    def test_the_last_number_is_deleted_too(self):
        """The last number is kept in the same file. Without it, the warning comes until the next entry is written."""
        gone = self.delete_outside(1, "DELETE FROM sqlite_sequence WHERE name = 'record'")
        self.assertIn(f"The first entry affected is number {gone}", self.record())

    def test_a_limit_the_last_number_is_set_back(self):
        """Not noticed, and known: somebody deletes the last entry and also sets back the last number in the same file."""
        gone = self.delete_outside(1, "UPDATE sqlite_sequence SET seq = seq - 1 WHERE name = 'record'")
        self.assertIsNone(self.tool.record.first_changed())
        self.write_one()
        self.assertIsNone(self.tool.record.first_changed())
        self.assertEqual(self.tool.record.entries()[-1]["row"], gone)

    def test_only_the_head_of_compliance(self):
        for name in ("payments", "headfinance", "mlro", "dpo", "handler1", "service", "admin"):
            self.assertIn(self.get(name, "/record").status_code, (403, 404), name)

    def test_no_account_number_at_all(self):
        """The Head of Compliance sees no digits of a bank account."""
        with self.tool.database.change() as db:
            self.tool.record.add(db, self.now, "payments", "New number entered for a fixed payee", "HMRC", ending="7788")
        self.assertNotIn("7788", self.record())
        self.assertIn("New number entered for a fixed payee", self.record())


class KeyboardTest(PagesTest):
    """Everything that can be used is a link, a button or a field, and the order of the page is the order of the Tab key."""
    ADDRESSES = ("/", "/lists", "/payments", "/payments/P-0002", "/matching", "/money-in", "/own-payments", "/done", "/tests")

    def test_nothing_needs_a_mouse(self):
        for name, addresses in (("payments", self.ADDRESSES), ("headcompliance", ("/", "/matching", "/done", "/record"))):
            for address in addresses:
                with self.subTest(name=name, address=address):
                    page = self.get(name, address).text
                    self.assertNotRegex(page, r"\son(click|mouse\w*|key\w*)=")
                    self.assertFalse([number for number in re.findall(r'tabindex="(-?\d+)"', page.replace('<main id="main" tabindex="-1">', "")) if number != "0"])  # "Go to the content" goes to main
                    self.assertFalse(re.findall(r"<a(?![^>]*\shref=)[^>]*>", page))
                    for field in re.findall(r'<(?:input|select)\b[^>]*>', page):
                        if 'type="hidden"' not in field and "aria-label=" not in field:
                            before = page[:page.index(field)]
                            self.assertGreater(before.rfind("<label"), before.rfind("</label>"), field)


if __name__ == "__main__":
    unittest.main()
