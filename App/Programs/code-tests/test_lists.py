"""One list a day, one release, and sending once."""
import unittest

from helpers import PM, TL, ToolTest, on

from app import lists, own
from app import payments as p
from app.lists import CannotRelease, day_of_list, fingerprint
from app.own import NotThisPerson

HF = "Head of Finance"


class ListTest(ToolTest):
    def setUp(self):
        super().setUp()
        self.first = self.approve("FW2001", 2500)
        self.second = self.approve("FW1021", 4000, ("teamleader", TL, "2027-01-04 11:00"), same_day=True)

    def state(self, number):
        return self.payment(number)["state"]

    def today(self):
        return self.tool.lists.of_day(self.now.date())

    def seen(self):
        return fingerprint(self.tool.lists.on(self.today()["number"]))

    def release(self, seen=None, by="payments", job=PM, **more):
        self.tool.lists.release(self.today()["number"], seen or self.seen(), by, job, self.now, **more)

    def files(self, start="list"):
        return sorted(file.name for file in self.tool.exchange.to.glob(f"{start}-*.csv"))

    def reasons(self):
        return [why for _, right, why in self.tool.lists.release_checks(self.today(), self.now) if not right]


class ClosingTest(ListTest):
    def test_on_which_list_a_payment_is(self):
        for approved, day in (("2027-01-04 12:59", "2027-01-04"), ("2027-01-04 13:00", "2027-01-05"), ("2027-01-08 13:05", "2027-01-11"), ("2027-03-25 15:00", "2027-03-30")):
            self.assertEqual(f"{day_of_list(on(approved))}", day)

    def test_the_list_closes_at_13_00(self):
        late = self.approve("FW1022", 9000, ("teamleader", TL, "2027-01-04 13:00"))
        early = self.approve("FW1022", 8000, ("teamleader", TL, "2027-01-04 12:59"))
        self.go("2027-01-04 12:59")
        self.assertIsNone(self.today())
        self.go("2027-01-04 13:05")
        self.assertEqual([row["number"] for row in self.tool.lists.on("L-270104")], [self.second, self.first, early])  # the same-day payment first
        self.assertEqual(self.state(late), p.READY)

    def test_nothing_is_sent_without_a_release(self):
        self.go("2027-01-04 15:29")
        self.assertEqual(self.files(), [])


class ReleaseTest(ListTest):
    def setUp(self):
        super().setUp()
        self.go("2027-01-04 13:20")

    def test_one_click_sends_the_list(self):
        self.release()
        self.assertEqual(self.state(self.first), p.NO_ANSWER)
        self.go("2027-01-04 13:21")
        self.assertEqual((self.state(self.first), self.payment(self.first)["sent_on"], self.today()["state"]), (p.SENT, "2027-01-04", lists.ANSWERED))
        self.assertEqual([row["state"] for row in self.core.ready_for_payments()], ["Sent", "Sent"])
        self.assertEqual(self.core.pots("2027-01-04"), {"cash": 0, "going_out": 310000, "tax": 0, "charges": 2500})  # only FW1018 still waits, and the same-day charge was taken

    def test_two_windows_send_it_once(self):
        seen = self.seen()
        self.release(seen)
        with self.assertRaisesRegex(CannotRelease, "This was already done."):
            self.release(seen)
        self.go("2027-01-04 13:25")
        with self.assertRaisesRegex(CannotRelease, "This was already done."):
            self.release(seen)
        self.assertEqual(self.files(), ["list-L-270104.csv"])

    def test_closed_after_the_release_and_before_the_file(self):
        write, self.tool.lists.write_files = self.tool.lists.write_files, lambda now: None
        self.release()
        self.assertEqual(self.files(), [])
        self.open()
        self.go("2027-01-04 13:22")
        self.assertEqual((self.files(), self.state(self.first)), (["list-L-270104.csv"], p.SENT))

    def test_closed_after_the_file_and_before_the_answer(self):
        self.release()
        before = (self.tool.exchange.to / "list-L-270104.csv").stat().st_mtime_ns
        self.open()
        self.go("2027-01-04 13:22")
        self.assertEqual((self.files(), (self.tool.exchange.to / "list-L-270104.csv").stat().st_mtime_ns), (["list-L-270104.csv"], before))
        self.assertEqual(self.state(self.first), p.SENT)

    def test_a_stop_and_a_cancelled_payment_give_the_same_words(self):
        for change in (lambda: self.core.stop_client("FW2001"), lambda: self.core.cancel(self.second, self.now)):
            seen = self.seen()
            change()
            with self.assertRaises(CannotRelease) as told:
                self.release(seen)
            self.assertEqual(f"{told.exception}", "The list has changed. Please look again.")
            self.assertEqual(self.files(), [])

    def test_a_payment_that_is_stopped_in_the_last_second_stays_here(self):
        ask, asked = self.core.one, []

        def last_question(number):
            asked.append(number)
            answer = ask(number)
            return answer | {"state": "On hold"} if number == self.first and asked.count(number) > 4 else answer
        self.core.one = last_question
        for calls in range(10):  # find the moment between the last check and the sending
            try:
                self.release()
                break
            except CannotRelease:
                self.fail("The stop came too early in this test")
        self.assertEqual((self.state(self.first), self.state(self.second)), (p.READY, p.NO_ANSWER))

    def test_no_answer_is_never_sent_again(self):
        self.plan("No answer, but paid", payment=self.first)
        self.plan("No answer, not paid", payment=self.second)
        self.release()
        self.go("2027-01-04 13:40")
        self.assertEqual([row["number"] for row in self.tool.lists.without_answer(self.now)], [self.first, self.second])
        self.go("2027-01-05 07:30")
        self.assertEqual((self.state(self.first), self.files()), (p.NO_ANSWER, ["list-L-270104.csv"]))

    def test_a_refused_payment_was_never_sent(self):
        self.plan("Refuse", payment=self.first, text="ACCOUNT CANNOT TAKE IT")
        self.release()
        self.go("2027-01-04 13:22")
        self.assertEqual((self.state(self.first), self.payment(self.first)["sent_on"]), (p.REFUSED, None))
        self.assertEqual(self.core.held_for(self.first), 250000)
        self.assertEqual([task["team"] for task in self.core.tasks()], ["Customer Services"])

    def test_who_may_release_and_when(self):
        for job in (TL, "Customer Services adviser", "Head of Compliance", HF):
            with self.assertRaises(NotThisPerson):
                self.release(job=job)
        self.go("2027-01-04 14:30")
        self.release(by="headfinance", job=HF)
        self.assertEqual(self.today()["released_by"], "headfinance")

    def test_after_15_30_it_goes_with_the_next_day(self):
        seen = self.seen()
        self.go("2027-01-04 15:30")
        with self.assertRaisesRegex(CannotRelease, "Today's list was not sent. It goes with the next working day."):
            self.release(seen)
        self.assertIn("no charge is taken", self.core.tasks()[0]["text"])
        self.go("2027-01-05 13:10")
        self.assertEqual({row["number"] for row in self.tool.lists.on("L-270105")}, {self.first, self.second})
        self.release(without_file=True)
        self.go("2027-01-05 13:12")
        self.assertEqual(self.core.pots("2027-01-05")["charges"], 0)

    def test_take_one_off_and_put_it_back(self):
        self.tool.lists.take_off(self.first, "payments", self.now)
        self.go()
        self.assertEqual([row["number"] for row in self.tool.lists.on("L-270104")], [self.second])
        self.tool.lists.put_back(self.first, "payments", self.now)
        self.assertEqual(len(self.tool.lists.on("L-270104")), 2)
        self.tool.lists.take_off(self.first, "payments", self.now)
        self.release()
        self.go("2027-01-04 13:25")
        self.assertEqual((self.state(self.first), self.state(self.second)), (p.READY, p.SENT))


class ReleaseChecksTest(ListTest):
    """Each of the 6 release checks broken in turn."""
    def setUp(self):
        super().setUp()
        self.go("2027-01-04 13:20")

    def blocked(self, words):
        self.assertEqual(len(self.reasons()), 1, self.reasons())
        self.assertIn(words, self.reasons()[0])
        with self.assertRaises(CannotRelease):
            self.release()
        self.assertEqual(self.files(), [])

    def test_all_right(self):
        self.assertEqual(self.reasons(), [])

    def test_1_a_payment_does_not_pass(self):
        self.core.new_bank_account("FW2001", "Priya Nambiar", "ZZ-00-02", "10269999", "2026-12-01")
        self.assertIn(self.first, self.reasons()[0])
        with self.assertRaises(CannotRelease):
            self.release()

    def test_2_not_enough_money(self):
        with self.core.database.change() as db:
            db.execute("UPDATE movements SET pence = -100000 WHERE pot = 'units_sold'")
        self.blocked("do not cover the list")

    def test_4_sending_is_stopped_here(self):
        with self.tool.database.change() as db:
            self.tool.stops.stop(db, self.now, "payments", "A test")
        self.blocked("All sending is stopped since 4 January 2027 at 13:20")

    def test_4_sending_is_stopped_in_core_admin(self):
        self.core.set("all stopped", "yes")
        self.blocked("stopped in core admin")

    def test_5_the_money_book_does_not_add_up(self):
        self.core.set("book wrong", "yes")
        self.blocked("money book")

    def test_6_a_document_has_a_new_version(self):
        self.tool.library.changed = lambda: [("11", "5")]
        self.blocked("Rules need checking: document 11 is now version 5. Nothing is sent until then.")

    def test_core_admin_cannot_be_reached(self):
        self.core.set("away", "yes")
        self.assertIn("Core admin cannot be reached. Nothing is sent until it is back.", self.reasons())
        with self.assertRaises(Exception):
            self.release()
        self.go("2027-01-04 13:30")
        self.core.set("away", "")
        self.assertEqual((self.files(), self.state(self.first)), ([], p.IN_LIST))


class TopUpWhileStoppedTest(ListTest):
    def test_only_a_top_up_goes_and_only_the_head_of_finance_releases_it(self):
        with self.tool.database.change() as db:
            top_up = self.tool.own.prepare(db, self.now, own.TOP_UP, 77250, "test", to=self.tool.payees.get("clients"), from_account=p.FERNHAVEN)
            self.tool.stops.stop(db, self.now, "The tool", "A payment that we did not send")
        self.tool.own.approve(top_up, "headfinance", HF, self.now)
        self.go()
        with self.assertRaises(NotThisPerson):
            self.tool.lists.release_top_up(top_up, "payments", PM, self.now)
        with self.assertRaises(CannotRelease):
            self.tool.lists.release_top_up(self.first, "headfinance", HF, self.now)
        self.tool.lists.release_top_up(top_up, "headfinance", HF, self.now)
        self.go("2027-01-04 12:05")
        self.assertEqual((self.state(top_up), self.state(self.first)), (p.SENT, p.READY))


class DocumentVersionsTest(unittest.TestCase):
    def test_a_new_version_of_document_11_is_noticed(self):
        import shutil
        import tempfile
        from pathlib import Path

        from app.library import FOLDERS, Library
        self.assertEqual(Library().changed(), [])
        with tempfile.TemporaryDirectory() as place:
            copy = Path(place) / "Library"
            shutil.copytree(FOLDERS[0], copy)
            (copy / "11 Withdrawals procedure.docx").unlink()
            (copy / "11 Withdrawals procedure.md").write_text("| Document | Version |\n| 11 | 5 | 1 January 2027 |")
            self.assertEqual(Library((copy, FOLDERS[0])).changed(), [("11", "5")])

    def test_a_new_phone_list_stops_no_payment(self):
        """The second part."""
        import tempfile
        from pathlib import Path

        from app.library import FOLDERS, Library
        with tempfile.TemporaryDirectory() as place:
            (Path(place) / "02 Teams and who does what.md").write_text("| Document | Version |\n| 02 | 10 | 1 January 2027 |")
            library = Library((Path(place), *FOLDERS))
            self.assertEqual((library.changed(), library.new_phone_list()), ([], ("02", "10")))


if __name__ == "__main__":
    unittest.main()
