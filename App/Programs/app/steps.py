"""The items of a test set, one after the other. In a whole test, each start is saved before the work, so that a stop is known and named.

A stop is not a mistake of the tool: the item that was running is done again once, and no finished item is ever done again. An error of the tool counts as wrong for its item.
"""
import sqlite3
import traceback
from pathlib import Path

from app.model import ModelStopped
from app.runs import ENDED, WHOLE, REHEARSAL, SETS, Steps, marked
from app.sets import NoTests

MODEL, REFUSED = "the AI model stopped", "the computer refused a file"
REFUSALS = {sqlite3.SQLITE_PERM, sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_FULL, sqlite3.SQLITE_CANTOPEN}
TOOL_ERROR = "The tool made an error"
WHOLE = ""  # the item of a set that is done as a whole


def why_stopped(error):
    """MODEL, REFUSED, or "" when it is an error of the tool. The cause behind an error counts too."""
    seen = []
    while error and error not in seen:
        if isinstance(error, ModelStopped):
            return MODEL
        if isinstance(error, OSError) and not isinstance(error, (FileNotFoundError, FileExistsError)):
            return REFUSED
        if isinstance(error, sqlite3.Error) and (getattr(error, "sqlite_errorcode", None) or 0) & 0xFF in REFUSALS:
            return REFUSED
        seen.append(error)
        error = error.__cause__ or error.__context__
    return ""


class NotStarted(Exception):
    """No item was running, so nothing counts as a try. The same command can be started again."""


class Stopped(Exception):
    """An item was running."""


class WholeSteps(Steps):
    """One set of a whole test. A set without the AI model is done as a whole."""
    def __init__(self, runs, test, part, model=None):
        self.runs, self.test, self.part, self.model, self.whole = runs, test, part, model, model is None
        self.run = runs.of_test(test).get(part)
        self.results, self.numbers_before = runs.so_far(self.run) if self.run else ([], 0)
        self.known, self.running, self.start = {}, None, None
        self.asked_before = model.full_numbers if model else 0

    @property
    def _full_numbers(self):
        return None if self.whole else self.numbers_before + self.model.full_numbers - self.asked_before

    def items(self, known):
        self.known = known
        if not self.run:
            size = None if self.part.replace(REHEARSAL, WHOLE) in SETS else len(known)
            self.run = self.runs.start(self.part, self.model, size, self.test)
        missing = self._missing()
        if missing:  # what comes before the first question belongs to its item
            self._begin(WHOLE if self.whole else missing[0])

    def do(self, item, work):
        if item not in self._missing():
            return
        if not self.whole:
            self._begin(item)
        try:
            found = work()
        except Exception as error:
            if isinstance(error, (NoTests, NotStarted)) or why_stopped(error):
                raise
            found = self._wrong(item, error)
        self._keep(found)

    def work(self, the_set):
        """Does the whole set, or what is missing of it. the_set gets these steps."""
        while True:
            try:
                the_set(steps=self)
            except (NoTests, NotStarted):
                self._end_the_start("")
                raise
            except Exception as error:
                why, missing = why_stopped(error), self._missing()
                if why and self.start:
                    self._end_the_start(why)
                    raise Stopped(why) from error
                if why and (missing or not self.known):
                    raise NotStarted(why) from error
                if not self.known:
                    raise
                for item in missing if self.whole else missing[:1]:
                    self._keep(self._wrong(item, error))
                if missing and not self.whole:  # the other items go on
                    continue
            self.runs.save(self.run, self.results, True, self._full_numbers, self.start)
            return

    def _missing(self):
        done = {row["item"] for row in self.results}
        return [item for item in self.known if item not in done]

    def _begin(self, item):
        if self.running == item:
            return
        if self.model and not self.model.there():
            raise NotStarted("the AI model does not run")
        self.start, self.running = self.runs.begin(self.run, item, None if self.whole else list(self.known).index(item) + 1), item

    def _keep(self, found):
        self.results.append(found)
        if not self.whole:
            self.runs.save(self.run, self.results, False, self._full_numbers, self.start)
            self.start = self.running = None

    def _end_the_start(self, why):
        """Without a reason it does not count as a try. When this is refused too, the next start of the command notices the stop."""
        try:
            if self.start:
                self.runs.end(self.start, ENDED if why else "", why)
        except sqlite3.Error:
            pass

    def _wrong(self, item, error):
        """Only the place of the error is shown, because its words could hold a full account number."""
        places = [place for place in traceback.extract_tb(error.__traceback__) if Path(place.filename).parent.name == "app"]
        where = f"{Path(places[-1].filename).name}, line {places[-1].lineno}" if places else "outside the tool"
        known = self.known[item]
        return marked(item, known["part"], known["expected"], TOOL_ERROR, f"{type(error).__name__}, {where}") | {name: value for name, value in known.items() if name not in ("part", "expected")}
