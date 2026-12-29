"""The tool goes on with a stand-in until the joined test with the real tool has passed, and the report of a test names each stand-in."""
import json
import unittest
from unittest import mock

from helpers import PagesTest, ToolTest, words

from app import joinings
from app.complaints import ComplaintsAgent
from app.core import CoreAdmin
from app.crm import Crm
from app.practice import marked
from app.rules import SETTINGS
from app.runs import TOOLS, TestRuns
from app.testcopy import TestCopy
from app.tool import Tool


def settings(**tools):
    return mock.patch.dict(SETTINGS, joinings=dict.fromkeys(TOOLS, "stand-in") | tools)


class RealOne:
    """Takes the place of a real tool that is joined."""


class JoiningTest(ToolTest):
    def setUp(self):
        super().setUp()
        nowhere = mock.patch.object(joinings, "RESULTS", self.place)
        nowhere.start()
        self.addCleanup(nowhere.stop)

    def result(self, right, of=14):
        (self.place / "joined-core_admin.json").write_text(json.dumps({"right": right, "of": of}))

    def test_the_result_of_the_joined_test_comes_with_the_program(self):
        """A new copy has no runs of its own. The joined test ran with these versions, before the copy was made."""
        with mock.patch.dict(joinings.LINKS, core_admin=lambda folder: RealOne()), settings(core_admin="real"):
            for right, of, joined in ((13, 14, False), (0, 0, False), (14, 14, True)):
                self.result(right, of)
                self.assertEqual(isinstance(self.start().core, RealOne), joined, (right, of))
            self.joined_test("core_admin", False)  # a run in this copy is newer
            self.assertNotIsInstance(self.start().core, RealOne)

    def test_data_from_the_stand_in_is_never_joined(self):
        """Both number their payments from P-0001, so an old payment could be taken for a new one."""
        self.approve("FW1004", "3000")
        self.go()
        self.result(14)
        with settings(core_admin="real"), self.assertRaisesRegex(SystemExit, "practice payments"):
            self.start()

    def start(self):
        return Tool(self.folder, clock=lambda: self.now)

    def joined_test(self, tool, good):
        runs = TestRuns(self.tool.database)
        run = runs.start(f"joined-{tool}", None, set_size=2)
        runs.save(run, [marked("J1", "Joined", "a", "a"), marked("J2", "Joined", "a", "a" if good else "b")], True)

    def test_every_tool_is_a_stand_in_today(self):
        self.assertEqual({tool: SETTINGS["joinings"][tool] for tool in TOOLS}, dict.fromkeys(TOOLS, "stand-in"))
        tool = self.start()
        self.assertEqual((type(tool.core), type(tool.complaints), type(tool.reader.crm)), (CoreAdmin, ComplaintsAgent, Crm))

    def test_only_the_settings_and_a_passed_joined_test_together_join_a_tool(self):
        with mock.patch.dict(joinings.LINKS, {tool: lambda folder: RealOne() for tool in TOOLS}):
            for name, found in (("core_admin", lambda tool: tool.core), ("complaints_agent", lambda tool: tool.complaints), ("crm", lambda tool: tool.reader.crm)):
                with self.subTest(name):
                    with settings(**{name: "real"}):
                        self.assertNotIsInstance(found(self.start()), RealOne)
                        self.joined_test(name, False)
                        self.assertNotIsInstance(found(self.start()), RealOne)
                        self.joined_test(name, True)
                        self.assertIsInstance(found(self.start()), RealOne)
                    self.assertNotIsInstance(found(self.start()), RealOne)
                    self.joined_test(name, False)  # the newest one counts
                    with settings(**{name: "real"}):
                        self.assertNotIsInstance(found(self.start()), RealOne)

    def test_the_test_copy_always_has_stand_ins(self):
        """It has data of its own, so no test ever writes into a real tool."""
        self.joined_test("core_admin", True)
        with mock.patch.dict(joinings.LINKS, core_admin=lambda folder: RealOne()), settings(core_admin="real"):
            copy = TestCopy(self.place / "copy")
            copy.make_new()
            self.assertIsInstance(copy.tool.core, CoreAdmin)


class JoiningPageTest(PagesTest):
    def test_the_tests_page_says_why_a_tool_is_a_stand_in(self):
        page = words(self.get("payments", "/tests"))
        self.assertIn("Policy admin: a stand-in. The tools are not joined yet.", page)
        with settings(core_admin="real"), mock.patch.object(joinings, "RESULTS", self.place):
            self.tool.joinings = joinings.Joinings(self.tool.database)
        page = words(self.get("payments", "/tests"))
        self.assertIn("Policy admin: a stand-in. The settings name the real tool, but its joined test has not passed. So the joining stays off.", page)
        self.assertIn("The complaints agent: a stand-in. The tools are not joined yet.", page)
        self.assertIn("The CRM: a stand-in. The tools are not joined yet.", page)


if __name__ == "__main__":
    unittest.main()
