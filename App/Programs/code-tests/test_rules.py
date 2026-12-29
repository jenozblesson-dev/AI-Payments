"""Rules and texts that can change."""
import ast
import re
import unittest
from string import Formatter

from helpers import PM, PROJECT, TL, AppTest, ToolTest, on, words

from app import explainer, own, rules
from app import payments as p
from app.exact import pence
from app.lists import day_of_list
from app.matching import OPENING
from app.texts import TEXTS, say

STAND_INS = {"core.py", "complaints.py"}  # they play the other tools
IN_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 10: "ten"}
NOT_USED_YET = {"aml_not_shown"}  # for later questions
NEVER = {"book_alone_up_to", "book_alone_same_days", "second_check_every", "second_check_within", "approvers", "released_by", "started_again_by"}


def new_value(test, rule, value, start=None):
    """Adds a value from a day on, only for this test."""
    values = rules.RULES[rule]["values"]
    test.addCleanup(rules.RULES[rule].__setitem__, "values", values)
    rules.RULES[rule]["values"] = [*values, {"from": start, "value": value}] if start else [{"from": None, "value": value}]


class StartDateTest(ToolTest):
    def test_the_list_closes_at_another_time_from_a_day_on(self):
        new_value(self, "list_closes", "12:00", "2027-01-11")
        early, late = (self.approve("FW2001", pounds, ("teamleader", TL, f"2027-01-{day} 12:30")) for day, pounds in (("08", 1000), (11, 1100)))
        self.go("2027-01-11 12:35")
        self.assertEqual([f"{day_of_list(moment)}" for moment in (on("2027-01-08 12:30"), on("2027-01-11 12:30"))], ["2027-01-08", "2027-01-12"])
        self.assertIn(early, [row["number"] for row in self.tool.lists.on("L-270108")] + [row["number"] for row in self.tool.lists.on("L-270111")])
        self.assertIsNone(self.payment(late)["list"])

    def test_unknown_money_keeps_the_days_of_its_arrival(self):
        new_value(self, "return_unknown", 5, "2027-01-11")
        self.plan("Money from a sender", day="2027-01-11", pounds="700.00", name="NOBODY KNOWN", sort_code="ZZ-00-05", account_number="60000077", reference="HELLO")
        found = {}
        for day in (13, 14, 15, 18):
            self.go(f"2027-01-{day} 08:05")
            for row in self.tool.payments.all("kind = ?", [own.SENT_BACK]):
                found.setdefault(row["name"], day)
        self.assertEqual(found, {"G HOLLINSHEAD": 14, "NOBODY KNOWN": 18})

    def test_the_limit_of_the_day_on_which_the_client_asked(self):
        old = self.approve("FW1022", 30000, asked_on="2026-11-30")
        new = self.approve("FW2001", 30000, asked_on="2026-12-01")
        self.go()
        self.assertEqual(self.payment(old)["state"], p.READY)
        self.assertEqual((self.payment(new)["state"], self.payment(new)["why"]), (p.NEEDS, say("second_approval_missing", self.now)))

    def test_the_next_try_keeps_the_first_day(self):
        first = self.approve("FW1022", 30000, asked_on="2026-11-30")
        self.go("2027-01-04 13:10")
        self.core.refused(first, self.now, "ACCOUNT CLOSED")
        again = self.approve("FW1022", 30000, ("teamleader", TL, "2027-01-04 13:20"), replaces=first)
        self.assertEqual(self.core.payment(again)["asked_on"], "2026-11-30")

    def test_an_extra_field_in_core_admins_list_is_no_problem(self):
        self.approve("FW2001", 1000)
        lines = self.core.ready_for_payments
        self.core.ready_for_payments = lambda: [row | {"something_new": "x"} for row in lines()]
        self.go()
        self.assertEqual(self.payment("P-0001")["state"], p.READY)


class NumbersAndTextsTest(AppTest):
    def patterns(self):
        """Each number of a rule as it could stand in a text, as a figure and as a word."""
        for name, rule in rules.RULES.items():
            for value in {entry["value"] if not isinstance(entry["value"], (dict, list)) else None for entry in rule["values"]} - {None}:
                unit = rule["unit"].removesuffix("s")
                if unit in ("time", "extension"):
                    yield name, re.escape(value)
                elif unit == "pound":
                    yield name, rf"\b({value}|{value:,}|{value:_}) pounds?\b"
                elif unit == "day of the month":
                    yield name, rf"\b({value}(th|nd)|{value - 1}th)\b"
                elif unit == "part":
                    yield name, r"\bquarter\b"
                elif unit == "booking":
                    yield name, r"\b(fifth|5th)\b"
                else:
                    yield name, rf"\b({value}|{IN_WORDS[value]}) {unit}s?\b"

    def sources(self):
        return {file.name: file.read_text(encoding="utf-8") for file in (PROJECT / "app").glob("*.py") if file.name not in STAND_INS}

    def test_no_number_of_a_rule_stands_in_the_code_or_in_a_text(self):
        texts = {f"texts.json, {name}": entry["text"] for name, text in TEXTS.items() for entry in text["words"]}
        for name, pattern in self.patterns():
            for place, text in (self.sources() | texts).items():
                with self.subTest(rule=name, place=place):
                    self.assertIsNone(re.search(pattern, text, re.IGNORECASE))

    def test_no_amount_of_a_rule_is_a_number_in_the_code(self):
        amounts = {entry["value"] * part for rule in rules.RULES.values() if rule["unit"] == "pounds" for entry in rule["values"] for part in (1, 100)}
        for place, source in self.sources().items():
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Constant) and type(node.value) is int and node.value != OPENING[p.FERNHAVEN]:
                    self.assertNotIn(node.value, amounts, f"{place}, line {node.lineno}")

    def test_no_text_stands_in_the_code(self):
        """Except in the instructions for the note, which only the AI reads: they may use the same words as a page."""
        sources = self.sources()
        self.assertIn(explainer.ASK[explainer.NOTE], sources["explainer.py"])
        sources["explainer.py"] = sources["explainer.py"].replace(explainer.ASK[explainer.NOTE], "")
        for name, text in TEXTS.items():
            for entry in text["words"]:
                piece = max((before for before, *_ in Formatter().parse(entry["text"])), key=len).strip()
                if len(piece) < 20:  # a few words, such as "Second check:", can also be a heading
                    continue
                for place, source in sources.items():
                    with self.subTest(text=name, place=place):
                        self.assertNotIn(piece, source)

    def test_every_text_is_used_and_names_its_rules(self):
        source = "".join(self.sources().values())
        for name, text in TEXTS.items():
            gaps = {gap for entry in text["words"] for _, gap, *_ in Formatter().parse(entry["text"]) if gap}
            self.assertEqual(set(text["uses"]), gaps & set(rules.RULES), name)
            if name not in NOT_USED_YET and not name.startswith(("next_", "todo_")):
                self.assertIn(f"{name}", source, name)

    def test_another_extension_and_another_time_reach_every_page(self):
        new_value(self, "mlro_extension", "4311")
        new_value(self, "list_closes", "12:30")
        self.go("2027-01-05 08:05")
        browser = self.sign_in("payments")
        self.assertIn("Phone extension 4311 today.", words(browser.get("/money-in")))
        self.assertIn("The list closes at 12:30.", words(browser.get("/lists")))
        for address in ("/", "/lists", "/lists/L-270104", "/payments", "/matching", "/money-in", "/own-payments", "/done", "/tests"):
            page = words(browser.get(address))
            self.assertNotIn("4310", page, address)
            self.assertNotIn("13:00", page.replace("4 January 2027 at 13:00", ""), address)


class ApprovalsAndSplitsTest(ToolTest):
    def test_who_can_give_the_first_approval(self):
        second = ("payments", PM, "2027-01-04 11:00")
        firsts = [("FW1022", ("headservice", "Head of Customer Services", "2027-01-04 10:00")), ("FW2001", ("teamleader", TL, "2027-01-01 10:00")), ("FW1006", ("headnewbusiness", "Head of New Business", "2027-01-04 10:00"))]
        numbers = [self.approve(client, 30000, first, second) for client, first in firsts]
        self.go("2027-01-04 13:05")
        self.assertEqual([self.payment(number)["state"] for number in numbers], [p.IN_LIST, p.IN_LIST, p.NEEDS])
        self.core.set("all stopped", "yes")
        self.go("2027-01-04 13:30")
        checks = self.tool.lists.release_checks(self.tool.lists.get("L-270104"), self.now)
        self.assertEqual([name for name, right, _ in checks if not right], ["Sending is not stopped"])
        self.assertEqual([self.payment(number)["state"] for number in numbers[:2]], [p.IN_LIST, p.IN_LIST])
        self.core.set("all stopped", "")
        self.go("2027-01-04 14:00")
        self.assertTrue(all(right for _, right, _ in self.tool.lists.release_checks(self.tool.lists.get("L-270104"), self.now)))

    def test_the_next_try_is_not_unusual(self):
        first = self.approve("FW1022", 15000)
        self.go()
        self.core.refused(first, self.now, "ACCOUNT CLOSED")
        with self.tool.database.change() as db:
            self.tool.payments.change(db, first, state=p.CAME_BACK)
        again = self.approve("FW1022", 15000, ("teamleader", TL, "2027-01-04 11:30"), replaces=first)
        self.go()
        self.assertEqual(self.payment(again)["state"], p.READY)

    def test_without_a_return_a_person_decides(self):
        self.approve("FW1022", 15000)
        again = self.approve("FW1022", "14999.99", ("teamleader", TL, "2027-01-04 11:30"))
        self.go()
        self.assertEqual(self.payment(again)["state"], p.NEEDS)
        self.assertIn("29,999.99", self.payment(again)["why"])
        self.assertEqual(pence("29999.99"), 2999999)


if __name__ == "__main__":
    unittest.main()
