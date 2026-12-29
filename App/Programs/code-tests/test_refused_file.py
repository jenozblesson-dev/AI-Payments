"""Windows can refuse to save a file for the bank while another program reads it. The tool tries again for up to 2 seconds. After that the page says so, and never that this person may not do it."""
import os
import time
import unittest
from fnmatch import fnmatch
from unittest import mock

from helpers import PM, PagesTest, on, words

from app import exchange, own
from app import payments as p

REPLACE = os.replace
REFUSED = "The computer refused a file for a moment. Below you see how it stands now."
TIME, LIST = "practice-time.txt", "list-*.csv"  # the first is written before the click is worked on, the second after the release was saved


class RefusedFileTest(PagesTest):
    DAYS = []

    def setUp(self):
        self.name, self.until = None, 0
        super().setUp()
        self.enterContext(mock.patch.object(exchange.os, "replace", self.refuses))

    def go(self, moment=None, bank_open=True):
        if moment == "2027-01-04 13:10" and not self.tool.payments.all():
            self.approve("FW2001", 2500)
        super().go(moment, bank_open)

    def refuses(self, half, file):
        if self.name and fnmatch(file.name, self.name) and time.monotonic() < self.until:
            raise PermissionError(13, "Access is denied", f"{file}")
        REPLACE(half, file)

    def refuse(self, name, seconds):
        self.name, self.until = name, time.monotonic() + seconds
        self.now = self.now.replace(minute=self.now.minute + 1)

    def release(self):
        return self.post("payments", "/lists/L-270104/release", seen=self.seen())

    def test_half_a_second_is_not_noticed(self):
        for name in (TIME, LIST):
            with self.subTest(name):
                self.setUp()
                self.refuse(name, 0.5)
                page = words(self.release())
                self.assertNotIn(REFUSED, page)
                self.assertIn("Released", page)
                self.assertEqual(len(list(self.tool.exchange.to.glob(LIST))), 1)

    def test_a_longer_refusal_before_the_release(self):
        self.refuse(TIME, 60)
        page = self.release()
        self.assertIn(REFUSED, words(page))
        self.assertNotIn("The Head of Finance can release", words(page))
        self.assertEqual((page.status_code, self.tool.lists.get("L-270104")["state"], self.payment("P-0001")["state"]), (200, "Closed", p.IN_LIST))
        self.assertIn('action="/lists/L-270104/release"', page.text)  # the list as it is: it can still be released
        self.name = None
        self.assertNotIn(REFUSED, words(self.release()))
        self.assertEqual(self.tool.lists.get("L-270104")["state"], "Released")

    def test_a_longer_refusal_after_the_release(self):
        self.refuse(LIST, 60)
        page = self.release()
        self.assertIn(REFUSED, words(page))
        self.assertNotIn('action="/lists/L-270104/release"', page.text)  # it was released
        self.assertEqual((self.tool.lists.get("L-270104")["state"], list(self.tool.exchange.to.glob(LIST))), ("Released", []))
        self.name = None
        self.go("2027-01-04 13:15")
        self.assertEqual((len(list(self.tool.exchange.to.glob(LIST))), self.payment("P-0001")["state"]), (1, p.SENT))
        self.assertEqual(len(self.tool.record.entries(what="File for the bank written")), 1)

    def test_an_approval(self):
        with self.tool.database.change() as db:
            number = self.tool.own.prepare(db, self.now, own.CHARGES, 500000, "practice", to=self.tool.payees.get("fernhaven"))
        self.refuse(TIME, 0.5)
        self.assertNotIn(REFUSED, words(self.post("payments", f"/payments/{number}/approve")))
        with self.tool.database.change() as db:
            number = self.tool.own.prepare(db, self.now, own.CHARGES, 600000, "practice 2", to=self.tool.payees.get("fernhaven"))
        self.refuse(TIME, 60)
        page = self.post("payments", f"/payments/{number}/approve")
        self.assertEqual(page.status_code, 200)
        self.assertIn(REFUSED, words(page))
        self.assertIn(f"payments, {PM}", words(page))  # the approval was saved, and the page shows it

    def test_the_other_pages_that_save_a_file(self):
        self.post("payments", "/tests/new-copy")
        self.refuse(TIME, 60)
        self.assertIn(REFUSED, words(self.post("payments", "/tests/clock", to_day="2027-01-04", to_time="12:30")))
        self.name = None
        self.post("payments", "/test-copy/leave")
        self.now = on("2027-01-04 13:20")
        with self.tool.database.change() as db:
            db.execute("INSERT INTO claims (number, month_end, total, state) VALUES ('TR-1', '2027-01-05', 100, 'Needs an approval')")
        self.refuse("claim-*.csv", 60)
        self.assertIn(REFUSED, words(self.post("payments", "/own-payments/claims/TR-1")))
        self.assertEqual(self.tool.duties.claim("TR-1")["state"], "Needs an approval")

    def test_a_person_who_may_not_is_still_refused(self):
        self.assertIn("The Head of Finance can release", words(self.post("headfinance", "/lists/L-270104/release", seen=self.seen())))


if __name__ == "__main__":
    unittest.main()
