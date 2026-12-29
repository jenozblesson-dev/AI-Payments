"""Every bank line has its place, and the gap is explained to the penny. The four days are played with the practice bank."""
import csv
import shutil
import unittest
from pathlib import Path

from helpers import PROJECT
from week import WeekTest

from app import differences as d
from app import payments as p
from app.exact import pence

FILES = PROJECT / "tests" / "bank-files"


def without_numbers(file):
    with open(file, newline="", encoding="utf-8") as opened:
        return sorted(tuple(value for name, value in row.items() if name != "Line") for row in csv.DictReader(opened))


class PracticeWeek(WeekTest):
    def test_the_whole_week(self):
        self.week()
        for file in sorted(FILES.glob("*.csv")):
            if "broken" not in file.name:
                with self.subTest(file.name):  # the bank writes exactly what is agreed
                    self.assertEqual(without_numbers(self.folder / "bank-exchange" / "from-bank" / file.name), without_numbers(file))
        for day, should, there, gap in ((4, "15034.41", "15034.41", "0"), (5, "19177.67", "16095.67", "-3082.00"), (6, "17100.00", "22345.50", "5245.50"), (7, "17600.00", "16855.50", "-744.50")):
            with self.subTest(day):
                found = self.tool.balance.of(f"2027-01-{day:02}")
                self.assertEqual((found["should"], found["there"], found["gap"]), (pence(should), pence(there), pence(gap)))
                self.assertEqual(sum(effect for _, _, effect in found["explained"]), found["gap"])
        self.assertEqual([self.tool.balance.of(f"2027-01-{day:02}", p.FERNHAVEN)["gap"] for day in (4, 5, 6, 7)], [0, 0, 0, 0])
        kinds = {row["payment"] or row["line"]: row["kind"] for row in self.tool.differences.open_ones() if row["kind"] not in d.MONEY_IN}
        self.assertEqual(sorted(kinds.values()), [2, 3, 4, 10])
        self.assertEqual([(row["kind"], row["how"]) for row in self.tool.differences.all("closed IS NOT NULL AND kind IN (1, 5, 6, 9)")],
                         [(5, "The bank put it right"), (6, "Core admin has put the money back"), (9, "The fund managers put it right"), (1, "The bank line arrived")])
        self.assertEqual(self.tool.balance.needed(), pence("762.50"))
        self.assertTrue(self.tool.stops.now())

    def test_the_top_up_follows_the_differences(self):
        self.week(6)
        top_up = self.payment("F-0004")
        self.assertEqual((top_up["kind"], top_up["amount"], top_up["state"]), ("Top-up of clients' money", pence("3100.00"), p.NEEDS_APPROVAL))
        self.assertEqual((self.payment("F-0003")["amount"], self.payment("F-0001")["amount"]), (pence("2177.67"), pence("2481.74")))
        self.wednesday()
        self.go("2027-01-07 08:05")
        back = self.payment("F-0005")
        self.assertEqual((back["kind"], back["amount"]), ("Taking back a top-up", pence("2327.50")))
        self.go("2027-01-08 08:05")
        self.assertEqual((self.payment("F-0005")["state"], self.payment("F-0006")["amount"]), (p.CANCELLED, pence("2337.50")))


class FileTest(WeekTest):
    DAYS = []

    def load(self, name):
        file = self.place_of / name
        return self.tool.matching.load(p.CLIENTS_MONEY, file, self.now)

    def setUp(self):
        super().setUp()
        self.place_of = Path(self.place) / "files"
        shutil.copytree(FILES, self.place_of)

    def test_a_broken_file(self):
        for day in (4, 5, 6):
            self.assertEqual(self.load(f"clients-2027-01-0{day}.csv"), "")
        self.assertIn("does not add up", self.load("clients-2027-01-07-broken.csv"))
        self.assertEqual(self.tool.matching.lines("day = '2027-01-07'"), [])
        self.assertEqual(self.load("clients-2027-01-07.csv"), "")
        self.assertIn("loaded before", self.load("clients-2027-01-07.csv"))

    def test_the_other_file_checks(self):
        self.assertIn("not the file that we wait for", self.load("clients-2027-01-05.csv"))
        self.assertIn("not the file that we wait for", self.load("fernhaven-2027-01-04.csv"))
        good = (self.place_of / "clients-2027-01-04.csv").read_text()
        for old, new, why in (("4000.00,Bra", "0.00,Bra", "cannot be read"), (",Out,4000", ",Back,4000", "cannot be read"), ("2027-01-04,Out,4000", ",Out,4000", "cannot be read"), ("4100.00", "4100.01", "does not add up"),
                              ("CLOSING", "", "cannot be read"), ("BL-C-270104-02", "BL-C-270104-01", "loaded before")):
            with self.subTest(new):
                (self.place_of / "changed.csv").write_text(good.replace(old, new))
                self.assertIn(why, self.load("changed.csv"))
        self.assertEqual(len(self.tool.record.entries(what="Bank file refused")), 8)


class FirstMorning(WeekTest):
    def test_the_lines_of_2026(self):
        self.go()
        found = {row["line"]: row["result"] for row in self.tool.matching.old_findings()}
        self.assertEqual(set(found), {"BL-2026-012", "BL-2026-023"})
        self.assertIn("3,100.00 are missing", found["BL-2026-012"])
        self.assertEqual(len(self.tool.matching.lines("day < '2027-01-01'")), 23)
        self.assertEqual([row["kind"] for row in self.tool.differences.open_ones()], [7])


if __name__ == "__main__":
    unittest.main()
