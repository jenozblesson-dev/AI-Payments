"""Which other tool is the real one, and which is still a stand-in. The tool goes on with a stand-in until the joined test with the real tool has passed."""
import json

from app import core_link
from app.rules import PROJECT, SETTINGS
from app.runs import PASSED, TOOLS, TestRuns
from app.texts import say

REAL = "real"  # in settings.json. The other word is stand-in
RESULTS = PROJECT / "test-results"
JOINED = "joined-"  # the saved joined tests are the sets joined-core_admin, joined-complaints_agent and joined-crm
LINKS = {"core_admin": lambda folder: core_link.from_the_environment(folder, SETTINGS["core_admin_address"])}  # {tool: a function that gives the real tool for this folder}


class Joinings:
    """Looks once, when the tool starts. Nothing changes from a stand-in to a real tool while the tool is open."""
    def __init__(self, database, folder=None):
        self.folder, runs = folder, TestRuns(database)
        newest = {tool: next(iter(runs.all(f"{JOINED}{tool}")), None) for tool in TOOLS}
        self.wanted = {tool for tool in TOOLS if SETTINGS["joinings"][tool] == REAL}
        self.real = {tool for tool in self.wanted if tool in LINKS and (newest[tool]["passed"] == PASSED if newest[tool] else passed_before(tool))}

    def open(self, tool, stand_in):
        return LINKS[tool](self.folder) if tool in self.real else stand_in()

    def lines(self, day):
        """For the Tests page: one line for each other tool."""
        texts = {tool: "joining_real" if tool in self.real else "joining_not_passed" if tool in self.wanted else "joining_stand_in" for tool in TOOLS}
        return [say(texts[tool], day, tool=first_capital(name)) for tool, name in TOOLS.items()]


def passed_before(tool):
    """The joined test of this version (code-tests/run_joined.py) ran before a new copy was made. Its result comes with the program."""
    file = RESULTS / f"{JOINED}{tool}.json"
    found = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"right": 0, "of": 0}
    return 0 < found["of"] == found["right"]


def first_capital(text):
    return text[0].upper() + text[1:]


def named(tools):
    """The names in one line, such as "Core admin, the complaints agent and the CRM"."""
    names = [TOOLS[tool] for tool in tools]
    return first_capital(" and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names))
