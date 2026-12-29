"""Each run of a practice set is saved with its facts, and says honestly if it passed."""
import re
import sqlite3
import time
import unittest
from unittest import mock

import run_ai_sets
from helpers import PagesTest, ToolTest, words
from test_explaining import right as says_the_facts
from test_reading import Pretend

from app import model as ai
from app import practice
from app.practice import marked
from app.rules import VERSION
from app.runs import NOT_JUDGED, NOT_MEASURED, NOT_PASSED, PASSED, SETS, TestRuns


class Real(ai.Model):
    """A pretend model that counts as a real one, only to test what the tool says about a real run."""
    pretend = False
    name = "a-model"


def rows(good, bad=0, **more):
    return [marked(f"X{n:02}", "X", "a", "a" if n < good else "b") | more for n in range(good + bad)]


class SavedRunsTest(ToolTest):
    def setUp(self):
        super().setUp()
        self.runs = TestRuns(self.tool.database)

    def run_of(self, part, results, model=Real(), finished=True):
        run = self.runs.start(part, model)
        self.runs.save(run, results, finished)
        return self.runs.facts(run)

    def test_the_facts_of_a_run(self):
        found = self.run_of("senders", rows(18, 2))
        self.assertEqual({name: found[name] for name in ("set", "right", "of", "set_size", "target", "passed", "model", "rules_version", "pretend", "finished")},
                         {"set": "senders", "right": 18, "of": 20, "set_size": 20, "target": 18, "passed": PASSED, "model": "a-model", "rules_version": VERSION, "pretend": False, "finished": True})
        self.assertRegex(found["real_date"], rf"^{time.strftime('%Y-%m-%d')} \d\d:\d\d$")
        self.assertEqual(self.run_of("senders", rows(17, 3))["passed"], NOT_PASSED)

    def test_the_target_belongs_to_the_set(self):
        """Another set can be smaller, with its own pass marks."""
        for part, enough, of, target in (("whole-senders", 9, 10, 9), ("whole-reasons", 5, 6, 5), ("whole-sums", 6, 6, 6), ("whole-payments", 8, 8, 8)):
            with self.subTest(part):
                found = self.run_of(part, rows(enough, of - enough))
                self.assertEqual((found["set"], found["target"], found["passed"]), (part, target, PASSED))
                self.assertEqual(self.run_of(part, rows(enough - 1, of - enough + 1))["passed"], NOT_PASSED)
        run = self.runs.start("whole-explanations", Real())
        self.runs.save(run, rows(5), True)
        self.assertEqual((self.runs.facts(run)["passed"], self.runs.facts(run)["target"], self.runs.facts(run)["set_size"]), (NOT_JUDGED, 4, 5))
        for n in range(5):
            self.runs.judge(run, f"X{n:02}", n > 0, "payments", self.now)
        self.assertEqual(self.runs.facts(run)["passed"], PASSED)

    def test_a_set_whose_size_is_not_written_down(self):
        run = self.runs.start("whole-mornings", None, set_size=14)
        self.runs.save(run, rows(14), True)
        self.assertEqual([self.runs.facts(run)[name] for name in ("set_size", "target", "passed")], [14, 14, PASSED])

    def test_a_part_of_a_set_is_neither_passed_nor_failed(self):
        """Also when the pass mark of the full set was reached."""
        for good, bad in ((18, 0), (19, 0), (2, 5)):
            found = self.run_of("senders", rows(good, bad))
            self.assertEqual((found["of"], found["set_size"], found["target"], found["passed"], found["finished"]), (good + bad, 20, 18, "", True))
        self.assertEqual(self.run_of("reasons", rows(5))["passed"], "")  # 5 of the 12 reasons are asked, and all 5 are right
        self.assertEqual(self.run_of("senders", rows(5), ai.Model(Pretend("x")))["passed"], "")
        self.assertEqual(self.run_of("explanations", rows(9))["passed"], "")

    def test_a_missed_death_fails_the_reasons(self):
        self.assertEqual(self.run_of("reasons", rows(12))["passed"], PASSED)
        self.assertEqual(self.run_of("reasons", rows(11) + [marked("R12", "Reasons", "Client may have died", "Not said") | {"missed_death": True}])["passed"], NOT_PASSED)

    def test_a_pretend_model_never_passes(self):
        found = self.run_of("senders", rows(20), ai.Model(Pretend("x")))
        self.assertEqual((found["passed"], found["pretend"], found["model"]), (NOT_MEASURED, True, "Pretend model"))

    def test_a_set_without_the_ai_can_pass(self):
        found = self.run_of("sums", rows(18), None)
        self.assertEqual((found["passed"], found["model"], found["pretend"]), (PASSED, "No AI model", False))

    def test_a_stopped_run_is_kept_and_says_nothing_about_passing(self):
        found = self.run_of("senders", rows(20), finished=False)
        self.assertEqual((found["finished"], found["passed"], found["right"], found["of"]), (False, "", 20, 20))

    def test_an_older_run_is_never_overwritten(self):
        first = self.runs.start("sums", None)
        self.runs.save(first, rows(17, 1), True)
        second = self.runs.start("sums", None)
        self.runs.save(second, rows(18), True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.runs.save(first, rows(18), True)
        for order in ("DELETE FROM runs_of_sets", "UPDATE runs_of_sets SET right_ones = 18"):
            with self.assertRaises(sqlite3.IntegrityError), self.tool.database.change() as db:
                db.execute(order)
        self.assertEqual([(run["right"], run["passed"]) for run in self.runs.all("sums")], [(18, PASSED), (17, NOT_PASSED)])

    def test_the_explanations_wait_for_a_person(self):
        run = self.runs.start("explanations", Real())
        self.runs.save(run, rows(9, 1), True)
        self.assertEqual((self.runs.facts(run)["passed"], self.runs.facts(run)["right"]), (NOT_JUDGED, 0))
        for n in range(9):
            self.assertEqual(self.runs.facts(run)["passed"], NOT_JUDGED)
            self.runs.judge(run, f"X{n:02}", True, "payments", self.now)
        self.assertEqual((self.runs.facts(run)["passed"], self.runs.facts(run)["right"]), (PASSED, 9))
        self.runs.judge(run, "X00", False, "payments", self.now)
        self.assertEqual((self.runs.facts(run)["passed"], self.runs.facts(run)["right"]), (NOT_PASSED, 8))
        self.runs.judge(run, "X09", True, "payments", self.now)  # code found a wrong number, so nobody can call it right
        self.assertEqual(self.runs.facts(run)["right"], 8)

    def test_the_set_of_explanations_has_the_ten_of_the_mornings(self):
        self.assertEqual((len(practice.run_explanations(ai.Model(says_the_facts))), SETS["explanations"]), (10, (9, 10)))

    def test_the_same_answer_to_every_text_can_never_reach_the_mark(self):
        rows = practice.run_texts(ai.Model(Pretend({"text": "Nothing is unusual."})))
        self.assertEqual((len(rows), SETS["texts"], SETS["whole-texts"]), (14, (13, 14), (5, 6)))
        self.assertEqual([row["item"] for row in rows if row["passed"]], [])
        self.assertTrue(all("Only the facts are shown. Code refused the last try: " in row["reason"] for row in rows if not row["passed"]))
        self.assertIn("Code refused the last try: You wrote 1 sentence. Write 2 to 6.", next(row["reason"] for row in rows if row["item"] == "T09"))

    def test_the_texts_are_asked_as_in_the_tool(self):
        """The AI gets the facts, and never what a right text says."""
        asked = []

        def send(body):
            asked.append(body["messages"][0]["content"])
            return Pretend({"text": "Nothing is unusual."})(body)
        rows = practice.run_texts(ai.Model(send))
        first = [text for text in dict.fromkeys(asked)]
        self.assertEqual(len(first), 14)
        for row, text in zip(rows, first):
            self.assertIn("\n".join(f"{name}: {value}" for name, value in row["facts"]), text)
            self.assertTrue(row["right_text"])
            self.assertNotIn(row["right_text"], text)
        self.assertTrue(first[0].startswith("Write the note above the list"))
        self.assertTrue(first[5].startswith("A person at Fernhaven Wealth has to decide"))
        for n, to, ask in ((8, "the bank", "the bank to look at it and put it right"), (11, "the fund managers", "them to put it right"), (12, "the client", "if this money is from them, and what it is for")):
            self.assertIn(f"question from Fernhaven Wealth to {to}. Say what we see", first[n])
            self.assertIn(f"and ask {ask}.", first[n])
        for n in range(8, 14):  # only the bank is told how to name a bank line
            self.assertEqual("Name it only together with the money that the bank shows" in first[n], n in (8, 10), n)
            self.assertEqual("Do not compare it with a payment of ours" in first[n], n == 9, n)

    def test_a_death_that_nobody_noticed_is_marked(self):
        self.assertFalse(any(row["missed_death"] for row in practice.run_reasons(ai.Model(Pretend({"kind": "Not said"})))))  # the word list finds each one
        with mock.patch.object(practice, "looks_like_a_death", lambda text: False):
            found = practice.run_reasons(ai.Model(Pretend({"kind": "Not said"})))
        self.assertTrue(any(row["missed_death"] for row in found))
        self.assertTrue(all(row["expected"] == "Client may have died" for row in found if row["missed_death"]))


class RunsPageTest(PagesTest):
    DAYS = []

    def run_set(self, which):
        self.post("payments", "/tests/run", which=which)
        for _ in range(400):
            if not self.app.state.web.ai_run.get(which, "").startswith("It is running"):
                break
            time.sleep(0.05)
        return words(self.get("payments", "/tests"))

    def test_a_person_judges_each_explanation(self):
        self.app.state.web.model = Real(says_the_facts)
        page = self.run_set("explanations")
        self.assertIn("Not judged yet", page)
        text = self.get("payments", "/tests").text
        items = re.findall(r'name="item" value="(E\d\d)"', text)
        self.assertEqual(len(set(items)), 10)
        run = re.search(r'name="run" value="(\d+)"', text)[1]
        self.assertEqual(self.post("headfinance", "/tests/judge", run=run, item="E01", right="yes").status_code, 404)
        for item in sorted(set(items)):
            self.post("payments", "/tests/judge", run=run, item=item, right="yes")
        page = words(self.get("payments", "/tests"))
        self.assertIn("10 of 10 right. Pass mark: 9 of 10. Passed.", page)

    def test_a_person_judges_the_texts_beside_what_a_right_one_says(self):
        def says_the_reason(body):
            """Right only for the sentence about an unusual payment."""
            why = re.search(r"^What is unusual: (.*)$", body["messages"][0]["content"], re.M)
            return Pretend({"text": why[1].replace(". ", ", and ") if why else "Nothing is unusual."})(body)
        self.app.state.web.model = Real(says_the_reason)
        page = self.run_set("texts")
        self.assertIn("0 of 14 right so far. Pass mark: 13 of 14. Not judged yet.", page)
        self.assertIn("A right text says The same amount goes to the same account as in P-0052", page)
        self.assertEqual(set(re.findall(r'name="item" value="(T\d\d)"', self.get("payments", "/tests").text)), {"T06", "T07", "T08"})

    def test_a_run_that_was_stopped_and_the_earlier_ones(self):
        good = {"message": {"content": '{"kind": "Account closed"}'}}
        answers = [good, good, ai.ModelStopped("x")]

        def send(body):
            answer = answers.pop(0) if len(answers) > 1 else answers[0]
            if isinstance(answer, Exception):
                raise answer
            return answer
        self.app.state.web.model = Real(send)
        page = self.run_set("reasons")
        self.assertIn("Not finished. It was stopped", page)
        self.app.state.web.model = ai.Model(Pretend({"kind": "Account closed"}))
        page = self.run_set("reasons")
        self.assertIn("A pretend model answered, so nothing was measured.", page)
        self.assertIn("Earlier runs", page)
        self.assertNotIn("Passed.", page)

class FromTheCommandLineTest(ToolTest):
    def test_the_file_holds_each_explanation_with_its_facts(self):
        """So that somebody can mark the texts without the app."""
        _, file = run_ai_sets.run("explanations", ai.Model(says_the_facts), TestRuns(self.tool.database), self.place)
        text = file.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n## E"), 10)
        self.assertIn("- In the bank account: 3,100.00 pounds too little", text)

    def test_the_file_holds_each_text_with_what_a_right_one_says(self):
        _, file = run_ai_sets.run("texts", ai.Model(Pretend({"text": "Nothing is unusual."})), TestRuns(self.tool.database), self.place)
        text = file.read_text(encoding="utf-8")
        self.assertEqual((text.count("\n## T"), text.count("\n**A right text says** (the AI did not see this): ")), (14, 14))
        self.assertIn("- Expected from the fund managers: 18,400.00 pounds", text)
        self.assertIn("Question to the fund managers. ", text)

    def test_the_run_is_saved_for_the_tests_page_too(self):
        found, file = run_ai_sets.run("reasons", ai.Model(Pretend({"kind": "Account closed"})), TestRuns(self.tool.database), self.place)
        text = file.read_text(encoding="utf-8")
        self.assertIn("# Reasons: 3 of 12 right, pass mark 11 of 12. Not measured", text)
        self.assertIn("Pretend model", text)
        self.assertEqual(TestRuns(self.tool.database).all("reasons")[0]["run"], found["run"])
        self.assertNotEqual(run_ai_sets.run("reasons", ai.Model(Pretend({"kind": "Account closed"})), TestRuns(self.tool.database), self.place)[1], file)


if __name__ == "__main__":
    unittest.main()
