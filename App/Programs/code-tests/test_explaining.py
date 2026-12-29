"""The AI explains each difference, writes the note above the list, and drafts a question. A pretend model answers here, so this proves the code and not the model."""
import json
import re
import unittest

from helpers import PagesTest, words
from test_reading import Pretend
from week import WeekTest

from app import differences as d
from app import explainer, own, practice
from app import model as ai
from app import payments as p
from app.exact import pounds
from app.moneyin import ASK

TWICE = "The bank paid P-0006 for Nadia and Tom Fairclough twice. The second payment is bank line BL-C-270105-05. The bank account now holds 3,100.00 pounds too little."
QUESTION = "Our payment P-0006 of 3,100.00 pounds is in your file twice, in the lines BL-C-270105-02 and BL-C-270105-05. Please look at this and put it right."
MONDAY = "4 payments, 44,547.33 pounds. One is a same-day payment for Brackenfold Joinery Ltd. 2 payments go to a bank account for the first time. Nothing is unusual."


def said(text):
    return {"text": text}


def right(body):
    """A model that says only what is in the facts it was given. It is right for each kind of text."""
    facts = dict(re.findall(r"^([^:\n]+): (.*)$", body["messages"][0]["content"], re.M))
    if "Payments on the list" in facts:
        text = f"{facts['Payments on the list']} payments, {facts['Total']}. Same-day: {facts['Same-day payments']}. {facts['Payments to a bank account for the first time']} go to a bank account for the first time. Nothing is unusual."
    else:
        text = f"{facts.get('What happened') or facts['What is unusual']}."
    return {"message": {"content": json.dumps(said(text))}}


class FactsTest(unittest.TestCase):
    """Every number and name in an answer is compared with the facts."""
    FACTS = [("Payment", "P-0006"), ("For", "Nadia and Tom Fairclough, FW1018"), ("We sent", "3,100.00 pounds"), ("Sent on", "5 January 2027"), ("Bank line", "BL-C-270105-05")]

    def problem(self, text, kind=explainer.DIFFERENCE, must=()):
        return explainer.problem(kind, text, self.FACTS, must)

    def test_what_is_in_the_facts_is_accepted(self):
        for text in (TWICE.replace("The bank account now holds", "It holds"), "The bank paid Tom Fairclough 3,100 pounds twice.", "On 5 January the bank paid 3100.00 pounds, again.", "The Payments Manager asks the bank about the Faircloughs' money.".replace("Faircloughs'", "Fairclough's")):
            self.assertEqual(self.problem(text), "", text)

    def test_what_is_not_in_the_facts_is_refused(self):
        for text, strange in (("The bank paid 3,200.00 pounds.", "3200"), ("The bank paid 3,100.50 pounds.", "3100.50"), ("The bank paid P-0007 twice.", "P-0007"), ("It was for FW1019.", "FW1019"), ("See bank line BL-C-270105-06.", "BL-C-270105-06"),
                              ("The bank paid it on 6 January.", "6"), ("The bank paid it seven times.", "7"), ("The bank paid Rosalind Fairclough twice.", "Rosalind"), ("It was sent to Barclays.", "Barclays")):
            self.assertIn(strange, self.problem(text), text)

    def test_what_is_not_known_only_when_the_facts_say_so(self):
        """In run 4 of 26 December 2026 the real model wrote "and it is not known what happened" about a difference that was known."""
        known, not_known = [("What happened", d.WORDS[d.TWICE]), *self.FACTS], [("What happened", d.WORDS[d.UNKNOWN]), *self.FACTS]
        for words in ("and it is not known what happened", "for an unknown reason", "and we do not know why", "and we don't know why", "and the bank does not know why", "but it is not clear why", "but it is unclear why", "but the cause isn't known", "but nobody knows why"):
            text = f"The bank paid it twice, {words}."
            self.assertIn("The facts do not say that something is not known.", explainer.problem(explainer.DIFFERENCE, text, known), text)
            self.assertEqual(explainer.problem(explainer.DIFFERENCE, text, not_known), "", text)
        self.assertEqual(explainer.problem(explainer.DIFFERENCE, "Money in, the client is known, but a booking check failed.", known), "")
        self.assertEqual(explainer.problem(explainer.DRAFT, "You paid it twice, and we do not know why. Please put it right.", known), "")  # only the explanations

    def test_a_note_never_says_that_nothing_is_unusual_when_something_is(self):
        """All numbers and P-0033 are there, and the text is refused all the same."""
        facts = [("Payments on the list", "5"), ("Total", "23,900.00 pounds"), ("Same-day payments", "none"), ("Payments to a bank account for the first time", "0")]
        why = ("Unusual", "P-0033 for Owen Prytherch: The bank says that the name is only close. It was explained: Only the spelling is different")
        text = "5 payments, 23,900.00 pounds. P-0033 has a name that is only close."
        must = ["5 payment", "23,900.00", "P-0033"]
        self.assertEqual(explainer.problem(explainer.NOTE, text, [*facts, why], must), "")
        for more in ("Nothing is unusual.", "There is nothing unusual.", "No payment is unusual.", "No payments are unusual.", "There are no unusual payments."):
            self.assertIn("A payment is unusual", explainer.problem(explainer.NOTE, f"{text} {more}", [*facts, why], must), more)
            self.assertEqual(explainer.problem(explainer.NOTE, f"5 payments, 23,900.00 pounds. {more}", [*facts, ("Unusual", "nothing")]), "", more)
        self.assertEqual(explainer.problem(explainer.NOTE, f"{text} Nothing else is unusual.", [*facts, why], must), "")

    def test_the_number_of_sentences(self):
        self.assertEqual(self.problem("One. Two. Three. It is four."), "Write 1 to 3 sentences.")
        self.assertEqual(self.problem(""), "Write 1 to 3 sentences.")
        self.assertEqual(self.problem("The bank paid it twice.", explainer.DRAFT), "You wrote 1 sentence. Write 2 to 6.")
        self.assertEqual(self.problem("One. Two.", explainer.UNUSUAL), "You wrote 2 sentences. Write 1.")
        self.assertEqual(self.problem("One. Two. Three. It is four. It is more.", explainer.NOTE), "You wrote 5 sentences. Write 2 to 4. Join sentences, and leave out what is none or 0.")

    def test_what_must_be_said(self):
        self.assertEqual(self.problem("The bank paid it twice.", must=["3,100.00", "P-0006"]), "Say this too: 3,100.00, P-0006.")
        self.assertEqual(self.problem("The bank paid it twice. Please look.", explainer.DRAFT, ["3,100.00", "P-0006"]), "Say this too, as part of a full sentence: 3,100.00, P-0006.")


class ExplainingTest(WeekTest):
    def pretend(self, *answers):
        self.tool.reader.model = ai.Model(Pretend(*answers))
        return self.tool.reader.model.send

    def one(self, kind):
        return next(row for row in self.tool.differences.open_ones() if row["kind"] == kind)

    def text(self, row):
        return self.tool.explainer.of(row["number"], self.tool.explainer.about_difference(row))

    def explain(self, row):
        self.tool.explainer.write(row["number"], explainer.DIFFERENCE, self.tool.explainer.about_difference(row))
        return self.text(row)

    def test_a_number_that_is_not_in_the_facts(self):
        self.week(6)
        row = self.one(d.TWICE)
        text = TWICE.replace("BL-C-270105-05", row["line"])
        send = self.pretend(said(text.replace("3,100.00", "3,200.00")))
        self.assertIsNone(self.explain(row))
        self.assertEqual(len(send.asked), 3)
        self.assertIn("This is not in the facts: 3200.", send.asked[1]["messages"][-1]["content"])
        self.pretend(said(text.replace("3,100.00", "3,200.00")), said(text))
        self.assertEqual(self.explain(row), text)

    def test_something_is_not_known(self):
        self.week(7)
        funds, unknown = self.one(d.FUNDS), self.one(d.UNKNOWN)
        self.pretend(said("The fund managers paid too much or too little, and it is not known what happened."))
        self.assertIsNone(self.explain(funds))
        text = "Money in, and we do not know from whom."
        self.pretend(said(text))
        self.assertEqual(self.explain(unknown), text)

    def test_every_open_difference_is_explained_once(self):
        """And one text for one set of facts."""
        self.week()
        self.tool.reader.model = ai.Model(right)
        rows = self.tool.differences.open_ones()
        self.assertGreaterEqual(self.tool.explainer.work(), len(rows))
        self.assertEqual([self.text(row) for row in rows], [f"{d.WORDS[row['kind']]}." for row in rows])
        self.assertEqual(self.tool.explainer.work(), 0)

    def test_the_first_sentence_names_the_kind_and_no_gap_is_not_told(self):
        """Without a gap the AI is not asked about the money in the bank account, and does not hear that there is none. It invented a reason for it."""
        self.week()
        self.tool.reader.model = send = ai.Model(right)
        asked = []
        send.send = lambda body: asked.append(body["messages"][0]["content"]) or right(body)
        for row in self.tool.differences.open_ones():
            del asked[:]
            self.explain(row)
            self.assertIn(f"What happened: {d.WORDS[row['kind']]}\n", asked[0])
            self.assertIn('The first sentence says everything that stands in the fact "What happened"', asked[0])
            self.assertNotIn("no gap", asked[0])
            self.assertEqual("bank account holds" in asked[0], bool(row["effect"]), row["kind"])
            self.assertEqual("In the bank account: " in asked[0], bool(row["effect"]), row["kind"])
        self.assertEqual({bool(row["effect"]) for row in self.tool.differences.open_ones()}, {True, False})

    def test_a_text_about_old_facts_is_not_shown(self):
        self.week(6)
        row = self.one(d.TWICE)
        self.pretend(said(TWICE.replace("BL-C-270105-05", row["line"])))
        self.assertTrue(self.explain(row))
        with self.tool.database.change() as db:
            self.tool.payments.change(db, "P-0006", client="Somebody Else")
        self.assertIsNone(self.text(row))
        self.assertIn(row["number"], [item for item, *_ in self.tool.explainer._due()])

    def test_the_model_is_away(self):
        """Nothing waits for the model."""
        self.week(6)
        send = self.pretend(ai.ModelStopped("no answer"))
        self.assertEqual((self.tool.explainer.work(), self.tool.explainer.work(), len(send.asked)), (0, 0, 1))
        self.assertIsNone(self.text(self.one(d.TWICE)))
        self.assertTrue(self.tool.balance.of("2027-01-05", p.CLIENTS_MONEY)["explained"])

    def test_no_full_account_number_goes_to_the_model(self):
        self.senders()
        self.plan("Money from a sender", day="2027-01-04", pounds="9.00", name="A 60000009", sort_code="ZZ-00-05", account_number="60000009", reference="FROM 60000009")
        self.mistakes()
        for step in (self.monday, self.tuesday, self.wednesday):
            step()
        self.go("2027-01-08 08:05")
        send = self.pretend(said("Nothing."))
        self.tool.explainer.work()
        for row in self.tool.differences.open_ones():
            if self.tool.explainer.can_draft(row, own.PM):
                self.tool.explainer.draft(row)
        self.assertGreater(len(send.asked), 20)
        for body in send.asked:
            self.assertNotRegex(json.dumps(body["messages"]), r"(?<![\d-])\d{8}(?!\d)")

    def test_an_explanation_changes_nothing(self):
        self.week()
        before = [dict(row) for row in self.tool.differences.all()], [dict(row) for row in self.tool.payments.all()]
        self.tool.reader.model = ai.Model(right)
        self.tool.explainer.work()
        self.assertEqual(before, ([dict(row) for row in self.tool.differences.all()], [dict(row) for row in self.tool.payments.all()]))

    # The question

    def test_the_question_names_the_payment_both_lines_and_the_amount(self):
        self.week(6)
        row = self.one(d.TWICE)
        first, second = [line["line"] for line in self.tool.matching.lines("payment = 'P-0006'")]
        question = QUESTION.replace("BL-C-270105-02", first).replace("BL-C-270105-05", second)
        send = self.pretend(said("Please look at our payment. It is in your file twice."), said(question))
        self.assertEqual(self.tool.explainer.draft(row), question)
        self.assertIn(f"Say this too, as part of a full sentence: P-0006, {second}, 3,100.00 pounds, {first}.", send.asked[1]["messages"][-1]["content"])

    def test_who_can_be_asked(self):
        """The bank, the fund managers, or a client that is known. Only the Payments Manager drafts."""
        self.week(7)
        can = {row["kind"] for row in self.tool.differences.open_ones() if self.tool.explainer.can_draft(row, own.PM)}
        self.assertLessEqual({d.NOT_OURS, d.FUNDS, d.BANK_CHARGE, d.CHECK_FAILED}, can)
        self.assertNotIn(d.UNKNOWN, can)
        self.assertFalse(any(self.tool.explainer.can_draft(row, own.HF) for row in self.tool.differences.open_ones()))
        row = self.one(d.CHECK_FAILED)
        send = self.pretend(said("10,000.00 pounds arrived on 5 January 2027 from KESTREL MOTORS LTD. Is this money from you, and what is it for?"))
        self.assertIn("10,000.00 pounds", self.tool.explainer.draft(row))
        self.assertIn("to the client.", send.asked[0]["messages"][0]["content"])

    def test_the_practice_set(self):
        """The set that the real model must pass: at least 9 of 10, and a person reads each text."""
        rows = practice.run_explanations(ai.Model(right))
        self.assertEqual((len(rows) == 10, {row["passed"] for row in rows}), (True, {True}), [row["reason"] for row in rows])
        rows = practice.run_explanations(ai.Model(Pretend(said("The bank lost 99 pounds."))))
        self.assertEqual({row["passed"] for row in rows}, {False})


class ExplainingPagesTest(PagesTest):
    def pretend(self, *answers):
        self.tool.reader.model = ai.Model(Pretend(*answers))

    def test_the_note_above_the_list(self):
        self.assertNotIn("Written by the AI", words(self.get("payments", "/lists")))
        rows = self.tool.lists.on(self.tool.lists.of_day(self.now.date())["number"])
        self.assertEqual([self.tool.explainer.about_list(some)[1][0] for some in (rows, rows[:1])], ["4 payments", "1 payment"])
        self.pretend(said("4 payments, 44,547.33 pounds. Nothing is unusual."), said(MONDAY))
        self.tool.explainer.work()
        page = words(self.get("payments", "/lists"))
        self.assertIn(f"{MONDAY} Written by the AI from the facts on this page.", page)
        self.post("payments", f"/lists/{self.tool.lists.of_day(self.now.date())['number']}/take-off", payment="P-0001")
        self.assertNotIn("Written by the AI", words(self.get("payments", "/lists")))

    def test_the_page_of_a_difference(self):
        self.plan("A payment of its own", day="2027-01-04", pounds="750.00", name="J SMITH", sort_code="ZZ-00-05", account_number="60000007", reference="ONLINE TRF")
        self.go("2027-01-05 08:05")
        row = next(row for row in self.tool.differences.open_ones() if row["kind"] == d.NOT_OURS)
        page = f"/differences/{row['number']}"
        self.assertNotIn("Written by the AI", words(self.get("payments", page)))
        text = f"{pounds(75000)} left our account for J SMITH, and we did not send it."
        self.pretend(said(text))
        self.tool.explainer.work()
        for name in ("payments", "headfinance", "headcompliance"):
            self.assertIn(text, words(self.get(name, page)))
        # The question
        self.assertNotIn("Draft a question", words(self.get("headfinance", page)))
        self.assertEqual(self.post("headfinance", f"{page}/draft").status_code, 404)
        self.pretend(ai.ModelStopped("x"))
        self.assertIn("The AI is not running.", words(self.post("payments", f"{page}/draft")))
        self.pretend(said("You lost 99 pounds. Why?"))
        self.assertIn("The AI wrote something that is not in the facts, so it is not shown.", words(self.post("payments", f"{page}/draft")))
        question = f"The line {row['line']} shows 750.00 pounds to J SMITH. We did not send it. Please put it right."
        self.pretend(said(question))
        shown = words(self.post("payments", f"{page}/draft"))
        self.assertIn(question, shown)
        self.assertIn("The tool sends nothing.", shown)
        self.assertIsNone(self.tool.differences.get(row["number"])["closed"])
        self.assertIn("payments sent the question on 5 January 2027", words(self.post("payments", f"{page}/question-sent")))
        self.go("2027-01-06 08:05")
        self.assertIn("payments sent the question on 5 January 2027", words(self.get("payments", page)))

    def test_an_unusual_payment_is_said_in_one_sentence(self):
        self.go("2027-01-05 10:55")
        payment = self.tool.payments.all("state = ?", [p.NEEDS])[0]
        text = f"The name of {payment['client']} is only close."
        self.pretend(said(text))
        self.tool.explainer.work()
        page = words(self.get("payments", f"/payments/{payment['number']}"))
        self.assertIn(f"{text} Written by the AI", page)

    def test_the_draft_goes_with_ask_the_client(self):
        self.plan("Money from a sender", day="2027-01-04", pounds="10000.00", name="KESTREL MOTORS LTD", sort_code="ZZ-00-05", account_number="60000005", reference="FW1024")
        self.go("2027-01-05 08:05")
        row = next(row for row in self.tool.differences.open_ones() if row["kind"] == d.CHECK_FAILED)
        question = "10,000.00 pounds arrived from KESTREL MOTORS LTD. Is this money from you, and what is it for?"
        self.pretend(said(question))
        self.assertIn("it goes to Customer Services", words(self.post("payments", f"/differences/{row['number']}/draft")))
        self.post("payments", f"/money-in/{row['line']}", client="FW1024", choice=ASK)
        self.assertIn(question, [task["text"] for task in self.core.tasks()])


if __name__ == "__main__":
    unittest.main()
