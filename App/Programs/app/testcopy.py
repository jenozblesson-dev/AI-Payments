"""The test copy: the same tool with its own data and a clock that can be moved forward. The real data stays on 4 January 2027."""
import shutil
from datetime import datetime, time

from app.core import CoreAdmin
from app.dates import LISTED, in_words
from app.texts import say
from app.tool import FIRST_DAY, LAST_DAY, Tool, busy_moments

START = datetime.combine(FIRST_DAY, time(12))
SECONDS_FOR_THE_BANK = 3


class CannotMove(Exception):
    pass


class TestCopy:
    __test__ = False  # its name starts with Test, but it is no code test

    def __init__(self, folder, seconds=SECONDS_FOR_THE_BANK):
        self.folder, self.seconds, self.tool = folder, seconds, None
        if (folder / "clock.txt").exists():
            self._open()

    def clock(self):
        return datetime.fromisoformat((self.folder / "clock.txt").read_text())

    def _set(self, now):
        (self.folder / "clock.txt").write_text(now.isoformat())

    def _open(self):
        self.tool = Tool(self.folder, clock=self.clock, core_admin=CoreAdmin(self.folder / "core-admin-stand-in.sqlite"))  # always the stand-in: the real policy admin never hears of these payments

    def make_new(self):
        """The old copy is thrown away."""
        old, self.tool = self.tool, None
        if old:
            old.lock.acquire()  # its last job is over
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True)
        self._set(START)
        self._open()
        self.tool.run()

    def move(self, to):
        """Goes from one busy moment to the next, and waits each time until the bank has done its part. Gives a message when the bank is closed."""
        now = self.clock()
        if to <= now or to.date() > LAST_DAY or not LISTED.may_be_working_day(to.date()):
            raise CannotMove(say("later_time", now, day=in_words(LAST_DAY)))
        with self.tool.lock:
            bank_open = True
            for moment in [*busy_moments(now, to), to]:
                self._set(moment)
                self.tool.run()
                bank_open = bank_open and self.tool.exchange.wait_for_bank(moment, self.seconds)
                self.tool.run()
        return "" if bank_open else say("bank_not_running", to)
