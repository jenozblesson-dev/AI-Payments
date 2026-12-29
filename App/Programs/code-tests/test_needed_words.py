"""A note, a sentence or a question to the bank that leaves out the reason, or what happened, is refused. The AI writes, and code only looks if the needed words are there."""
import re
import unittest
from string import Formatter

from helpers import PagesTest, words
from test_reading import Pretend

from app import differences as d
from app import model as ai
from app import payments as p
from app.explainer import DRAFT, NOTE, UNUSUAL, problem, question_to, sentences
from app.needed import reasons_in
from app.texts import TEXTS

CLOSE, UNCHECKED = "The bank says that the name is only close.", "The bank cannot check the name."
SAME = "The same amount goes to the same bank account as in P-0052."
TOGETHER = "Together with P-0047, P-0053, this client takes 27,700.00 pounds within 5 working days. Above 25,000 pounds, two people approve."
NOT_A_RECORD = "Ask to put it right, not to correct a record or a figure."
TWO = "This bank account belongs to two clients: FW1012 and FW1008."


def note(*unusual, same_day="none", first="0", count="5"):
    return [("Payments on the list", count), ("Total", "23,900.00 pounds"), ("Same-day payments", same_day), ("Payments to a bank account for the first time", first),
            ("Unusual", " ".join(f"{number} for {who}: {why} It was explained: Customer Services called the client" for number, who, why in unusual) or "nothing")]


class NeededWordsTest(unittest.TestCase):
    def test_the_needed_words_are_part_of_the_reason(self):
        """So that a change of a reason cannot leave old needed words behind."""
        found = {name: text for name, text in TEXTS.items() if "needed" in text}
        self.assertEqual(set(found), {"name_close", "name_cannot_check", "same_payment_again", "split_payment", "account_of_two_clients"})
        for name, text in found.items():
            for entry in text["words"]:
                for needed in text["needed"]:
                    self.assertIn(needed.casefold(), entry["text"].casefold(), name)
                self.assertEqual(sum(gap == "payments" or gap == "clients" for _, gap, *_ in Formatter().parse(entry["text"])), name not in ("name_close", "name_cannot_check"))

    def test_each_reason_is_found_in_the_facts(self):
        self.assertEqual(reasons_in(f"{CLOSE} {TOGETHER} {TWO} {SAME} {UNCHECKED}"), [
            (CLOSE, ["name", "close"]), (TOGETHER, ["P-0047", "P-0053", "27,700.00", "5 working days"]), (TWO, ["two clients", "FW1012", "FW1008"]),
            (SAME, ["same amount", "same bank account", "P-0052"]), (UNCHECKED, ["check the name"])])

    def test_a_sentence_says_the_whole_reason(self):
        facts = [("Payment", "P-0056"), ("For", "Celeste Vautrin, FW1011"), ("Amount", "2,750.00 pounds")]
        for why, wrong, right in (
                (SAME, "The amount is the same as in P-0052.", "The same amount goes to the same bank account as in P-0052."),
                (TWO, "The bank account of FW1012 also belongs to FW1008.", "The bank account belongs to two clients, FW1012 and FW1008."),
                (TOGETHER, "With P-0047, this client takes 27,700.00 pounds within 5 working days.", "Together with P-0047 and P-0053, this client takes 27,700.00 pounds within 5 working days."),
                (CLOSE, "The bank is not sure about the name.", "The name is only close, says the bank."),
                (UNCHECKED, "The bank did not answer.", "The bank cannot check the name.")):
            with self.subTest(why):
                self.assertEqual(problem(UNUSUAL, wrong, [*facts, ("What is unusual", why)]), f"Say the whole reason: {why}")
                self.assertEqual(problem(UNUSUAL, right, [*facts, ("What is unusual", why)]), "")
        both = [*facts, ("What is unusual", f"{CLOSE} {SAME}")]
        self.assertEqual(problem(UNUSUAL, "The name is only close.", both), f"Say the whole reason: {SAME}")
        self.assertEqual(problem(UNUSUAL, "The name is only close, and the same amount goes to the same bank account as in P-0052.", both), "")

    def test_a_note_gives_each_unusual_payment_its_own_reason(self):
        facts = note(("P-0044", "Quayside Marine Supplies Ltd", TOGETHER), ("P-0046", "Peter Wanjala", SAME))
        begin = "There are 5 payments, 23,900.00 pounds."
        first, second = "P-0044: together with P-0047 and P-0053 it is 27,700.00 pounds within 5 working days", "P-0046: the same amount goes to the same bank account as in P-0052"
        self.assertEqual(problem(NOTE, f"{begin} Unusual are {first}, and {second}.", facts), "")
        self.assertEqual(problem(NOTE, f"{begin} Unusual are {second}, and {first}.", facts), "")
        self.assertEqual(problem(NOTE, f"{begin} P-0044 and P-0046 are unusual. {first}, and {second}.", facts), "")
        self.assertEqual(problem(NOTE, f"{begin} Unusual are {first}, and P-0046.", facts), f"Say right behind P-0046 why it is unusual: {SAME}")
        self.assertEqual(problem(NOTE, f"{begin} P-0044 and P-0046 are unusual.", facts), f"Say right behind P-0044 why it is unusual: {TOGETHER} Say right behind P-0046 why it is unusual: {SAME}")
        # The reason of one does not count for the other
        self.assertEqual(problem(NOTE, f"{begin} Unusual are P-0044, and {second}. Together with P-0047 and P-0053 it is 27,700.00 pounds within 5 working days.", facts), f"Say right behind P-0044 why it is unusual: {TOGETHER}")

    def test_the_number_of_another_unusual_payment_inside_a_reason(self):
        facts = note(("P-0044", "A Client", CLOSE), ("P-0046", "A Client", SAME.replace("P-0052", "P-0044")))
        self.assertEqual(problem(NOTE, "There are 5 payments. P-0044 has a name that is only close, and for P-0046 the same amount goes to the same bank account as in P-0044.", facts), "")
        self.assertEqual(problem(NOTE, "There are 5 payments. P-0044 is unusual, and for P-0046 the same amount goes to the same bank account as in P-0044.", facts), f"Say right behind P-0044 why it is unusual: {CLOSE}")

    def test_one_payment_that_was_explained_twice(self):
        facts = note(("P-0044", "A Client", CLOSE), ("P-0044", "A Client", SAME))
        self.assertEqual(problem(NOTE, "There are 5 payments. P-0044 has a name that is only close.", facts), f"Say right behind P-0044 why it is unusual: {SAME}")

    def test_a_question_to_the_bank_says_what_happened(self):
        facts = [("Payment", "P-0061"), ("We sent", "4,150.00 pounds"), ("Bank line", "BL-C-270111-06"), ("The money", "left our account, 4,510.00 pounds")]
        for kind, wrong, right in (
                (d.TWICE, "The bank lines show P-0061.", ("The bank paid P-0061 twice.", "It was paid two times.")),
                (d.NOT_OURS, "We do not recognise this payment.", ("We did not send it.", "We didn't make this payment.", "It was not sent by us.", "We have not made it.")),
                (d.OTHER_AMOUNT, "The bank paid 4,510.00 pounds.", ("We sent 4,150.00 pounds, and the bank paid 4,510.00 pounds.",)),
                (d.OTHER_ACCOUNT, "The money went away.", ("It went to another bank account.", "It went to a different account.", "It is in the wrong account.")),
                (d.BANK_CHARGE, "The bank took 4,510.00 pounds.", ("The bank took a charge.", "The bank paid interest."))):
            what = ("What happened", d.WORDS[kind])
            with self.subTest(what[1]):
                self.assertEqual(problem(DRAFT, f"{wrong} Please put it right.", [what, *facts]), f"Say what happened: {what[1]}.")
                for text in right:
                    self.assertEqual(problem(DRAFT, f"{text} Please put it right.", [what, *facts]), "", text)
        self.assertEqual(problem(DRAFT, "We expected 4,150.00 pounds. Please put it right.", [("What happened", d.WORDS[d.FUNDS]), *facts]), "")
        self.assertEqual(problem(DRAFT, "4,510.00 pounds arrived. Is it from you?", facts), "")  # to a client

    def test_the_bank_is_not_asked_to_correct_a_record(self):
        facts = [("What happened", d.WORDS[d.TWICE]), ("Payment", "P-0061")]
        for ask in ("Please correct the record.", "Please put the records right.", "Could you update your records?", "Please make sure that the record is corrected.", "Please amend the bank record.", "Please fix the transaction record.", "Please make sure that the figures are corrected.", "Please correct the details.", "Could you amend this entry?", "Please update your data."):
            self.assertEqual(problem(DRAFT, f"The bank paid P-0061 twice. {ask}", facts), NOT_A_RECORD, ask)
        for ask in ("Please put it right.", "Our records show it once. Please put it right.", "Please correct this payment.", "Please look at these details and put the payment right."):
            self.assertEqual(problem(DRAFT, f"The bank paid P-0061 twice. {ask}", facts), "", ask)
        funds = [("What happened", d.WORDS[d.FUNDS])]
        self.assertEqual(problem(DRAFT, "Too much arrived. Please make sure that the figures are corrected.", funds), NOT_A_RECORD)
        self.assertEqual(problem(DRAFT, "Too much arrived. Please make sure that the amount is corrected.", funds), "")
        self.assertEqual(problem(DRAFT, "Money arrived. Please correct our records if it is not from you.", [("The money", "came into our account")]), "")  # to a client

    def test_a_question_about_money_that_we_did_not_send(self):
        for kind, begin in ((d.NOT_OURS, "The bank shows a payment that we did not send."), (d.BANK_CHARGE, "The bank took a charge.")):
            facts = [("What happened", d.WORDS[kind]), ("The money", "left our account, 467.80 pounds")]
            for more in ("This is different from what we sent.", "We have sent another amount.", "We've sent something else.", "It is not the payment we sent."):
                self.assertEqual(problem(DRAFT, f"{begin} {more} Please put it right.", facts), "We sent nothing here. Leave out what we sent.", more)
            for more in ("We have not sent it.", "It was not sent by us."):
                self.assertEqual(problem(DRAFT, f"{begin} {more} Please put it right.", facts), "", more)
            how = question_to("the bank", facts)["how"]
            self.assertIn("Do not compare it with a payment of ours.", how)
            self.assertNotIn("Keep what we sent", how)
        self.assertIn("Keep what we sent and what the bank shows apart.", question_to("the bank", [("What happened", d.WORDS[d.TWICE]), ("We sent", "1.00 pounds")])["how"])

    def test_only_the_bank_is_told_what_the_first_sentence_says(self):
        self.assertIn(f'that it is about: "{d.WORDS[d.TWICE]}".', question_to("the bank", [("What happened", d.WORDS[d.TWICE])])["how"])
        self.assertEqual([question_to(to, [("What happened", "x")])["how"] for to in ("the client", "the fund managers")], ["", ""])


class NoteAgainstTheFactsTest(unittest.TestCase):
    """Who is same-day, and how many payments go to an account for the first time."""
    def refused(self, facts, *texts, words):
        for text in texts:
            with self.subTest(text):
                self.assertEqual(problem(NOTE, f"There are {facts[0][1]} payments, 23,900.00 pounds. {text}", facts), words)

    def test_nobody_is_same_day(self):
        facts = note(("P-0119", "Priya Nambiar", UNCHECKED))
        end = "P-0119 is unusual, because the bank cannot check the name."
        self.refused(facts, f"Priya Nambiar is a same-day payment. {end}", f"There are 5 same-day payments. {end}", f"P-0119 is a same-day payment. {end}", f"Nothing goes to a new account, and Priya Nambiar has a same-day payment. {end}",
                     words="Same-day payments: none. Name exactly these as same-day, and nobody else.")
        self.refused(facts, end, f"No payments are same-day payments. {end}", f"The same-day payments are none. {end}", f"There are zero same-day payments. {end}", f"None are same-day, and none go to a bank account for the first time. {end}", words="")

    def test_the_same_day_payments_are_the_ones_in_the_facts(self):
        facts = note(("P-0119", "Priya Nambiar", UNCHECKED), same_day="Samir and Leila Haddadin, Daniel Oduya", count="6")
        end = "P-0119 is unusual, because the bank cannot check the name."
        two = "Samir and Leila Haddadin and Daniel Oduya"
        self.refused(facts, f"6 of 6 payments are same-day, for {two}. {end}", f"There are 6 payments same-day payments, for {two}. {end}", f"All payments are same-day payments, for {two}. {end}", f"Six same-day payments are for {two}. {end}",
                     f"Daniel Oduya has a same-day payment. {end}", f"{two} and Priya Nambiar have same-day payments. {end}", f"There are 2 same-day payments. They are for {two}. {end}", f"{two} and P-0119 are same-day. {end}",
                     words="Same-day payments: Samir and Leila Haddadin, Daniel Oduya. Name exactly these as same-day, and nobody else.")
        self.refused(facts, f"{two} have same-day payments. {end}", f"2 of 6 payments are same-day, for {two}. {end}", f"The two same-day payments are for {two}. {end}", f"Samir and Leila Haddadin have a same-day payment. Daniel Oduya has a same-day payment too. {end}", words="")

    def test_the_same_client_is_same_day_and_unusual(self):
        facts = note(("P-0119", "Priya Nambiar", UNCHECKED), same_day="Priya Nambiar")
        self.refused(facts, "Priya Nambiar has a same-day payment. P-0119 for Priya Nambiar is unusual, because the bank cannot check the name.", words="")

    def test_a_name_with_an_initial_is_no_new_sentence(self):
        """J. Marlowe is client FW1005."""
        facts = note(("P-0119", "J. Marlowe", UNCHECKED), same_day="J. Marlowe", first="2")
        self.refused(facts, "J. Marlowe has a same-day payment, and 2 payments go to a bank account for the first time. P-0119 for J. Marlowe is unusual, because the bank cannot check the name.", words="")

    def test_a_sentence_can_end_with_an_initial(self):
        """Bank names often do. Only a name that stands in the facts, dot included, runs on after the dot."""
        given = "Name of the other side: MARLOWE J\nFor: J. Marlowe, FW1005"
        self.assertEqual(sentences("It came from MARLOWE J. We do not know it.", given), ["It came from MARLOWE J.", "We do not know it."])
        self.assertEqual(sentences("It is for J. Marlowe. It came in.", given), ["It is for J. Marlowe.", "It came in."])
        self.assertEqual(len(sentences("It is for J. Marlowe-Smith.", given)), 2)
        self.assertEqual(len(sentences("It is for K. Marlowe.", given)), 2)

    def test_only_the_same_day_payments_may_be_counted(self):
        facts = note(("P-0119", "Priya Nambiar", UNCHECKED), same_day="Osian Treharne, Victor Dresen", count="12")
        two, end = "Osian Treharne and Victor Dresen", "P-0119 is unusual, because the bank cannot check the name."
        self.refused(facts, f"There are 2 same-day payments, for {two}. {end}", f"2 payments are same-day, for {two}. {end}", words="")
        self.refused(facts, f"{two} have same-day payments. 2 payments are unusual. {end}", f"There are 2 same-day payments, for {two}. 2 payments are unusual. {end}", words="This is not in the facts: 2. Use only the numbers of the facts.")
        facts = note(("P-0119", "Priya Nambiar", UNCHECKED), same_day="Osian Treharne, Victor Dresen, Leonard Ashcombe", count="12")
        self.refused(facts, f"There are three same-day payments, for {two} and Leonard Ashcombe. {end}", words="")
        self.refused(facts, f"{two} and Leonard Ashcombe have same-day payments. Three payments are unusual. {end}", words="This is not in the facts: 3. Use only the numbers of the facts.")

    def test_no_payment_number_is_called_same_day(self):
        """The facts give only names, so also not the number of an unusual payment of a client who has a same-day payment."""
        facts = note(("P-0231", "Pellworth Interiors Ltd", SAME), same_day="Pellworth Interiors Ltd")
        end = "P-0231 is unusual, because the same amount goes to the same bank account as in P-0052."
        self.refused(facts, f"P-0231 for Pellworth Interiors Ltd is a same-day payment. {end}", f"Pellworth Interiors Ltd has the same-day payment P-0052. {end}", words="Same-day payments: Pellworth Interiors Ltd. Name exactly these as same-day, and nobody else.")
        self.refused(facts, f"Pellworth Interiors Ltd has a same-day payment. {end}", f"Pellworth Interiors Ltd has a same-day payment, and {end}", words="")

    def test_no_payment_number_stands_among_the_same_day_names(self):
        """Also not behind or in front of an "and", which otherwise ends a part of the sentence."""
        facts = note(("P-0231", "Pellworth Interiors Ltd", SAME), same_day="Pellworth Interiors Ltd, Nadia and Tom Fairclough")
        one, other = "Pellworth Interiors Ltd", "Nadia and Tom Fairclough"
        why = "is unusual, because the same amount goes to the same bank account as in P-0052"
        self.refused(facts, *(f"{text} P-0231 {why}." for text in (
            f"P-0231, {one} and {other} are same-day payments.", f"P-0231 for {one} and {other} have same-day payments.", f"{one}, P-0231, and {other} both have a same-day payment.",
            f"The same-day payments are {one}, {other} and P-0231.", f"There are same-day payments for {one}, P-0231 and {other}.", f"Same-day payments: {one} and {other} and P-0231 for {one}.")),
            words="Same-day payments: Pellworth Interiors Ltd, Nadia and Tom Fairclough. Name exactly these as same-day, and nobody else.")
        self.refused(facts, f"{one} and {other} have same-day payments, and P-0231 {why}.", f"The same-day payments are {one} and {other}, and P-0231 for {one} {why}.", f"The same-day payments are {one} and {other} and P-0231 {why}.",
                     f"P-0231 {why}, and {one} and {other} have same-day payments.", words="")

    def test_a_name_in_the_facts_with_an_apostrophe(self):
        """The Quillon Grandchildren's Trust is client FW1028."""
        for name in ("The Quillon Grandchildren's Trust", "THE QUILLON GRANDCHILDREN'S TRUST"):
            facts = note(("P-0239", name, UNCHECKED))
            for said in (name, "The Quillon Grandchildren's Trust", "The Quillon Grandchildren’s Trust"):
                self.refused(facts, f"P-0239 for {said} is unusual, because the bank cannot check the name.", words="")
        self.refused(note(("P-0239", "The Quillon Trust", UNCHECKED)), "P-0239 for The Quillon Grandchildren's Trust is unusual, because the bank cannot check the name.", words="This name is not in the facts: Grandchildren.")

    def test_the_first_time_payments(self):
        for first, wrong, right in (
                ("2", ("5 payments go to a bank account for the first time.", "Payments go to a bank account for the first time.", "No payments go to a bank account for the first time."), ("2 payments go to a bank account for the first time.", "Two of 5 payments go to a bank account for the first time.", "Both go to a bank account for the first time.")),
                ("1", ("Nadia and Tom Fairclough, 1 payment, go to a bank account for the first time.", "P-0119 is 1 payment to a bank account for the first time."), ("One payment goes to a bank account for the first time.",)),
                ("5", ("Some payments go to a bank account for the first time.",), ("All 5 payments go to a bank account for the first time.", "All payments go to a bank account for the first time.")),
                ("0", ("5 payments go to a bank account for the first time.", "Payments go to a bank account for the first time."), ("No payments go to a bank account for the first time.", "Zero payments are first-time payments."))):
            facts = note(("P-0119", "Nadia and Tom Fairclough", UNCHECKED), first=first)
            end = "P-0119 is unusual, because the bank cannot check the name."
            self.refused(facts, *(f"{text} {end}" for text in wrong), words=f"{first} payment{' goes' if first == '1' else 's go'} to a bank account for the first time. Say only the number, and name nobody.")
            self.refused(facts, *(f"{text} {end}" for text in right), words="")

    def test_a_name_with_and_does_not_end_a_part(self):
        facts = note(same_day="Nadia and Tom Fairclough", first="2")
        self.refused(facts, "Nadia and Tom Fairclough have a same-day payment, and 2 payments go to a bank account for the first time. Nothing is unusual.", words="")
        self.refused(facts, "There is a same-day payment for Nadia and Tom Fairclough, and for 2 payments Nadia and Tom Fairclough use a bank account for the first time.", words="2 payments go to a bank account for the first time. Say only the number, and name nobody.")


class NeededWordsPagesTest(PagesTest):
    def test_the_page_shows_only_the_whole_reason(self):
        self.go("2027-01-05 10:55")
        payment = self.tool.payments.all("state = ?", [p.NEEDS])[0]
        why = self.tool.checks.open_question(payment, self.now.date()).why
        page = f"/payments/{payment['number']}"
        self.tool.reader.model = ai.Model(Pretend({"text": f"This payment for {payment['client']} is unusual."}))
        self.tool.explainer.work()
        self.assertNotIn("Written by the AI", words(self.get("payments", page)))
        with self.tool.database.change() as db:
            db.execute("DELETE FROM explanations")
        text = f"It is unusual: {re.sub(r'[.] (?=[A-Z])', ', and ', why)}"
        self.tool.reader.model = ai.Model(Pretend({"text": "It is unusual."}, {"text": text}))
        self.tool.explainer.work()
        self.assertIn(f"{text} Written by the AI", words(self.get("payments", page)))


if __name__ == "__main__":
    unittest.main()
