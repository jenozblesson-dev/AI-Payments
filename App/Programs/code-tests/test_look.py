"""The common look of all staff tools."""
import re
import unittest

from helpers import PagesTest, words

from app import pages
from app.texts import TEXTS


class LookTest(PagesTest):
    def panel(self, page):
        found = re.findall(r'(?s)<section class="green">.*?</section>', page.text)
        self.assertEqual(len(found), 1)
        return words(found[0])

    def way(self, page):
        """[(done, now or nothing, words)]"""
        steps = re.findall(r'(?s)<li( class="(?:done|now)"[^>]*)?>(.*?)</li>', page.text.split('<ol class="way">')[1].split("</ol>")[0])
        for kind, said in steps:
            self.assertEqual("done" in kind, '<span class="unseen">, done</span>' in said)
            self.assertEqual("now" in kind, 'aria-current="step"' in kind)
        return [("done" if "done" in kind else "now" if "now" in kind else "", words(said.split("<span")[0])) for kind, said in steps]

    def release(self):
        self.post("payments", "/lists/L-270104/release", seen=self.seen())
        self.go()

    def test_the_frame(self):
        page = self.get("payments", "/payments?find=Nambiar").text
        self.assertEqual(re.findall(r'(?:stylesheet" href|script src)="([^"]+)"', page), ["/static/base.css", "/static/staff.css", "/static/payments.css", "/static/staff.js"])
        self.assertRegex(page, r'(?s)<header><a class="brand" href="/">.*<strong>Fernhaven Wealth</strong><span>Payments</span>.*<form class="find" action="/payments">.*name="find" value="Nambiar".*</header>\s*<div class="desk">\s*<nav class="menu" id="pages"')
        self.assertIn('<a href="/payments" aria-current="page">Payments</a>', page)
        self.assertNotIn(" style=", page)

    def test_the_menu_says_how_much_waits(self):
        page = self.get("payments", "/tests").text
        self.assertIn('Money in<span class="count">1<span class="unseen"> waiting</span></span></a>', page)
        self.assertIn('>Matching</a>', page)

    def test_the_admin_system_has_its_visible_name_on_every_page(self):
        """The saved words, the rules and the facts for the AI keep the old name, so nothing that was measured changes."""
        self.assertIn("Core admin", TEXTS["core_away"]["words"][0]["text"])
        for address in ("/", "/lists", "/matching?of=2026", "/payments/P-0001", "/tests", "/tests/report"):
            self.assertNotIn("core admin", words(self.get("payments", address)).casefold(), address)
        self.assertIn("Policy admin&#x27;s money book adds up", self.get("payments", "/lists").text)
        page = pages.page("Core admin", '<p aria-label="Ask core admin">It is in core admin.</p><button value="Core admin pays">Core admin pays</button>')
        self.assertIn('<p aria-label="Ask policy admin">It is in policy admin.</p><button value="Core admin pays">Policy admin pays</button>', page)

    def test_who_may_find_nothing_gets_no_search(self):
        self.assertIn('class="find"', self.get("complaints", "/").text)
        self.assertNotIn('class="find"', self.browser().get("/sign-in").text)

    def test_home_shows_the_first_thing_in_the_panel_and_the_others_below(self):
        page = self.get("payments", "/")
        self.assertIn("<h1>Good day, Hollis</h1>", page.text)
        self.assertIn('<h1>Good day, Hollis</h1>\n<p class="note">Monday 4 January 2027</p>', page.text)
        self.assertIn("<title>Home</title>", page.text)
        self.assertEqual(self.panel(page), "Needs you Release today's list: 4 payments, 44,547.33 pounds Open the list")
        self.assertIn("4 payments, 44,547.33 pounds. The list is closed and waits for the release. Open the list", words(page))
        self.assertRegex(page.text, r'(?s)<h2>Next</h2>\s*<ul class="rows"><li><div><strong><a href="/money-in">Decide about 1,000.00 pounds from G HOLLINSHEAD</a></strong><p>They arrived on 30 December 2026.</p></div><a class="button quiet" href="/money-in" aria-label="Decide about 1,000.00 pounds from G HOLLINSHEAD">Decide</a></li>')

    def test_home_before_the_first_payment(self):
        with self.tool.database.change() as db:
            db.execute("DELETE FROM lists")
            db.execute("UPDATE payments SET state = 'Sent'")
        self.assertIn("Nothing is on it yet. The list closes at 13:00. Open the list", words(self.get("payments", "/")))

    def test_home_without_a_task_has_no_panel(self):
        page = self.get("headcompliance", "/")
        self.assertNotIn('class="green"', page.text)
        self.assertIn("Nothing at the moment.", words(page))

    def test_the_list_shows_its_release_and_how_far_it_is(self):
        page = self.get("payments", "/lists")
        self.assertEqual(self.panel(page), "Release 44,547.33 pounds 4 payments. All 6 release checks are right. Release 4 payments, 44,547.33 pounds")
        self.assertEqual(self.way(page), [("done", "The list closed at 13:00"), ("now", "The Payments Manager releases it before 15:30"), ("", "The bank answers for each payment")])
        self.release()
        page = self.get("payments", "/lists")
        self.assertIn("The bank accepted everything.", self.panel(page))
        self.assertEqual(self.way(page), [("done", "The list closed at 13:00"), ("done", "Released by payments at 13:10"), ("done", "The bank answered")])

    def test_a_check_that_is_not_right_stands_in_the_panel(self):
        self.post("payments", "/sending/stop")
        page = self.panel(self.get("payments", "/lists"))
        self.assertIn("4 payments. Not all 6 release checks are right. All sending is stopped since 4 January 2027 at 13:10.", page)
        self.assertNotIn("All 6", page)

    def test_a_payment_shows_how_far_it_is(self):
        page = self.get("payments", "/payments/P-0001")
        self.assertEqual(self.panel(page), "Withdrawal 2,500.00 pounds In today's list")
        self.assertEqual(self.way(page), [("done", "Approved, 4 January 2027 at 09:20"), ("done", "On the list L-270104"), ("now", "Goes to the bank"), ("", "The bank answers")])
        self.release()
        self.assertEqual(self.way(self.get("payments", "/payments/P-0001"))[2:], [("done", "Sent to the bank, 4 January 2027"), ("done", "The bank accepted it")])

    def test_who_sees_only_the_progress_gets_no_panel_and_no_steps(self):
        page = self.get("complaints", "/payments/P-0001").text
        self.assertNotIn('class="way"', page)
        self.assertNotIn('class="green"', page)


if __name__ == "__main__":
    unittest.main()
