"""The saved runs of the practice sets. Each run keeps its facts for good: a finished run can never be changed or deleted.

A run is saved from its first answer on. When the model or the tool stops in the middle, the run stays there as not finished, and says nothing about passing.
"""
import json
from datetime import datetime

from app.rules import VERSION

SETS = {  # the pass mark and the size of each set. Another set can be smaller, with its own
    "payments": (27, 27), "mornings": (36, 36), "sums": (18, 18), "senders": (18, 20), "reasons": (11, 12), "explanations": (9, 10), "texts": (13, 14),
    "whole-payments": (8, 8), "whole-sums": (6, 6), "whole-senders": (9, 10), "whole-reasons": (5, 6), "whole-explanations": (4, 5), "whole-texts": (5, 6),
}
TOOLS = {"core_admin": "core admin", "complaints_agent": "the complaints agent", "crm": "the CRM"}  # the other tools that can be a stand-in
JUDGED_BY_A_PERSON = ("explanations", "whole-explanations", "texts", "whole-texts")
PASSED, NOT_PASSED, NOT_JUDGED, NOT_MEASURED = "Passed", "Not passed", "Not judged yet", "Not measured"
WHOLE, REHEARSAL, NO_RESULT = "whole-", "rehearsal-", "Rehearsal, no result"  # a rehearsal never says "Passed"
OPEN, FINISHED, STOPPED_TWICE = "Open", "Finished", "The same item stopped twice"  # how a whole test stands
DONE, ENDED, NO_TRY, SILENT = "Done", "Stopped", "No try", "the program ended without a message"  # how a start of an item ended
TABLES = (
    """CREATE TABLE IF NOT EXISTS runs_of_sets (row INTEGER PRIMARY KEY AUTOINCREMENT, part TEXT, right_ones INTEGER, of_all INTEGER, set_size INTEGER, target INTEGER, passed TEXT, model TEXT, rules_version TEXT,
       real_date TEXT, pretend INTEGER, finished INTEGER, results TEXT, stand_ins TEXT, full_numbers INTEGER)""",
    "CREATE TRIGGER IF NOT EXISTS runs_no_change BEFORE UPDATE ON runs_of_sets WHEN OLD.finished BEGIN SELECT RAISE(ABORT, 'a finished run cannot be changed'); END",
    "CREATE TRIGGER IF NOT EXISTS runs_no_delete BEFORE DELETE ON runs_of_sets BEGIN SELECT RAISE(ABORT, 'a run cannot be deleted'); END",
    # One whole test: what must stay the same, and how it stands
    "CREATE TABLE IF NOT EXISTS tests (row INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, at TEXT, same TEXT, state TEXT)",
    # Each start of an item. ended is empty while it runs. number is its place in the set, or empty for a set that is done as a whole
    "CREATE TABLE IF NOT EXISTS starts (row INTEGER PRIMARY KEY AUTOINCREMENT, run INTEGER, item TEXT, number INTEGER, at TEXT, ended TEXT, why TEXT)",
    "CREATE TRIGGER IF NOT EXISTS starts_no_change BEFORE UPDATE ON starts WHEN OLD.ended != '' BEGIN SELECT RAISE(ABORT, 'a start that ended cannot be changed'); END",
    "CREATE TRIGGER IF NOT EXISTS starts_no_delete BEFORE DELETE ON starts BEGIN SELECT RAISE(ABORT, 'a start cannot be deleted'); END",
    "CREATE TRIGGER IF NOT EXISTS tests_no_delete BEFORE DELETE ON tests BEGIN SELECT RAISE(ABORT, 'a test cannot be deleted'); END",
    "CREATE TABLE IF NOT EXISTS judgements (row INTEGER PRIMARY KEY, run INTEGER, item TEXT, is_right INTEGER, by TEXT, at TEXT)",
)


class TestRuns:
    def __init__(self, database):
        self.database = database
        database.make(*TABLES)
        there = {row["name"] for row in database.rows("PRAGMA table_info(runs_of_sets)")}
        database.make(*(f"ALTER TABLE runs_of_sets ADD COLUMN {column}" for column in ("stand_ins TEXT", "full_numbers INTEGER", "test INTEGER") if column.split()[0] not in there))

    def start(self, part, model, set_size=None, test=None):
        """model is None for a set that needs no AI. set_size is given for a set that is not in SETS, such as a single morning: there everything must be right.
        Every set of the Tests page plays the other tools itself, so all of them are stand-ins. A joined test will say something else here."""
        target, size = (set_size, set_size) if set_size else SETS[part.replace(REHEARSAL, WHOLE)]
        name, pretend = ("No AI model", False) if model is None else ("Pretend model", True) if model.pretend else (model.name, False)
        with self.database.change() as db:
            return db.execute("INSERT INTO runs_of_sets (part, right_ones, of_all, set_size, target, passed, model, rules_version, real_date, pretend, finished, results, stand_ins, test) VALUES (?, 0, 0, ?, ?, '', ?, ?, ?, ?, 0, '[]', ?, ?)",
                              [part, size, target, name, VERSION, f"{datetime.now():%Y-%m-%d %H:%M}", pretend, json.dumps(list(TOOLS)), test]).lastrowid

    def save(self, run, results, finished=False, full_numbers=None, start=None):
        """After each answer, and at the end. full_numbers says how often a full account number stood in a text for the AI model. start is the start of the item that is done now."""
        found = self.database.rows("SELECT * FROM runs_of_sets WHERE row = ?", [run])[0]
        judged = found["part"].replace(REHEARSAL, WHOLE) in JUDGED_BY_A_PERSON
        right = 0 if judged else sum(row["passed"] for row in results)
        whole = finished and len(results) == found["set_size"]  # a part of a set is neither passed nor failed
        passed = "" if not whole else NO_RESULT if found["part"].startswith(REHEARSAL) else NOT_MEASURED if found["pretend"] else NOT_JUDGED if judged else self._passed(right, found["target"], results)
        with self.database.change() as db:
            db.execute("UPDATE runs_of_sets SET right_ones = ?, of_all = ?, passed = ?, finished = ?, results = ?, full_numbers = ? WHERE row = ?", [right, len(results), passed, finished, json.dumps(results), full_numbers, run])
            if start:
                db.execute("UPDATE starts SET ended = ? WHERE row = ?", [DONE, start])

    @staticmethod
    def _passed(right, target, results):
        """The whole pass mark counts. A death that nobody noticed fails the set, whatever else was right."""
        return PASSED if right >= target and not any(row.get("missed_death") for row in results) else NOT_PASSED

    def judge(self, run, item, is_right, by, now):
        """A person read one explanation or text. When the same one is judged again, the last word counts, and both stay saved."""
        with self.database.change() as db:
            db.execute("INSERT INTO judgements (run, item, is_right, by, at) VALUES (?, ?, ?, ?, ?)", [run, item, is_right, by, f"{now:%Y-%m-%d %H:%M}"])

    # A whole test

    def newest_test(self, kind):
        rows = self.database.rows("SELECT * FROM tests WHERE kind = ? ORDER BY row DESC LIMIT 1", [kind])
        return rows[0] | {"same": json.loads(rows[0]["same"])} if rows else None

    def new_test(self, kind, same):
        with self.database.change() as db:
            db.execute("INSERT INTO tests (kind, at, same, state) VALUES (?, ?, ?, ?)", [kind, f"{datetime.now():%Y-%m-%d %H:%M}", json.dumps(same), OPEN])
        return self.newest_test(kind)

    def close_test(self, test, state):
        with self.database.change() as db:
            db.execute("UPDATE tests SET state = ? WHERE row = ?", [state, test])

    def of_test(self, test):
        """{set: its run}"""
        return {row["part"]: row["row"] for row in self.database.rows("SELECT row, part FROM runs_of_sets WHERE test = ? ORDER BY row", [test])}

    def so_far(self, run):
        """(the saved results, how often a full account number was counted)"""
        row = self.database.rows("SELECT results, full_numbers FROM runs_of_sets WHERE row = ?", [run])[0]
        return json.loads(row["results"]), row["full_numbers"] or 0

    def begin(self, run, item, number):
        """Saved before the item starts, so that a stop is known also when the laptop just goes off."""
        with self.database.change() as db:
            return db.execute("INSERT INTO starts (run, item, number, at, ended, why) VALUES (?, ?, ?, ?, '', '')", [run, item, number, f"{datetime.now():%Y-%m-%d %H:%M}"]).lastrowid

    def end(self, start, how, why):
        with self.database.change() as db:
            db.execute("UPDATE starts SET ended = ?, why = ? WHERE row = ?", [how or NO_TRY, why, start])

    def notice_a_silent_stop(self, test):
        """An item that started, and of which nothing more is known."""
        for row in self.database.rows("SELECT starts.row FROM starts JOIN runs_of_sets ON runs_of_sets.row = starts.run WHERE test = ? AND ended = ''", [test]):
            self.end(row["row"], ENDED, SILENT)

    def stops(self, test):
        """Each stop, the oldest first, with again: how the next start of the same item ended, or None."""
        rows = self.database.rows("SELECT starts.*, part FROM starts JOIN runs_of_sets ON runs_of_sets.row = starts.run WHERE test = ? AND ended != ? ORDER BY starts.row", [test, NO_TRY])
        return [row | {"again": next((later["ended"] for later in rows if later["row"] > row["row"] and (later["run"], later["item"]) == (row["run"], row["item"])), None)} for row in rows if row["ended"] == ENDED]

    def facts(self, run):
        """The facts of one run, with what a person has judged since. Each result of a judged set has "judged": True, False, or None while nobody has read it."""
        row = self.database.rows("SELECT * FROM runs_of_sets WHERE row = ?", [run])[0]
        results, right, passed = json.loads(row["results"]), row["right_ones"], row["passed"]
        if row["part"].replace(REHEARSAL, WHOLE) in JUDGED_BY_A_PERSON:
            said = {one["item"]: bool(one["is_right"]) for one in self.database.rows("SELECT item, is_right FROM judgements WHERE run = ? ORDER BY row", [run])}
            for one in results:  # code found something wrong already, so nobody has to read it
                one["judged"] = said.get(one["item"]) if one["passed"] else False
            right = sum(one["judged"] is True for one in results)
            if passed == NOT_JUDGED and all(one["judged"] is not None for one in results):
                passed = self._passed(right, row["target"], results)
        return {"run": row["row"], "set": row["part"], "right": right, "of": row["of_all"], "set_size": row["set_size"], "target": row["target"], "passed": passed, "model": row["model"], "rules_version": row["rules_version"],
                "real_date": row["real_date"], "pretend": bool(row["pretend"]), "finished": bool(row["finished"]), "results": results,
                "stand_ins": json.loads(row["stand_ins"]) if row["stand_ins"] else list(TOOLS), "full_numbers": row["full_numbers"]}  # an older run had all three stand-ins too, and nobody counted the numbers

    def all(self, part):
        """The newest first."""
        return [self.facts(row["row"]) for row in self.database.rows("SELECT row FROM runs_of_sets WHERE part = ? ORDER BY row DESC", [part])]


def marked(item, part, expected, actual, reason=""):
    return {"item": item, "part": part, "expected": expected, "actual": actual, "passed": expected == actual, "reason": reason}


class Steps:
    """For a practice set and the building project's own examples: what is there so far is saved after each item, and an error ends the run."""
    def __init__(self, save=lambda results: None):
        self.results, self._save = [], save

    def items(self, known):
        """{item: the parts of its result that are known before}. Called before the work begins."""

    def do(self, item, work):
        self.results.append(work())
        self._save(self.results)


def run_and_save(runs, part, model, work):
    """Runs one practice set and saves it answer by answer. work(model, steps) gives the results. What stops it goes on to the caller, and the run stays as not finished."""
    if model:
        run, before = runs.start(part, model), model.full_numbers
        runs.save(run, work(model, Steps(lambda so_far: runs.save(run, so_far))), True, model.full_numbers - before)
    else:  # it takes a few seconds, and a cell that the test program does not know leaves no run behind
        results = work()
        run = runs.start(part, None, None if part.replace(REHEARSAL, WHOLE) in SETS else len(results))
        runs.save(run, results, True)
    return runs.facts(run)
