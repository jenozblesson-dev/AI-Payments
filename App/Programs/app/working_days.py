"""The calendar of the tool: the list of bank holidays, and after its end what a person said each morning."""
from app.dates import HOLIDAYS, Days, in_words, months_before
from app.own import HF, PM, NotAllowed, NotThisPerson
from app.rules import value
from app.texts import say

YES, NO = ANSWERS = ("Yes", "No")


class WorkingDays(Days):
    def __init__(self, database, record, clock):
        self.database, self.record, self.today = database, record, lambda: clock().date()
        database.make("CREATE TABLE IF NOT EXISTS working_days_said (day TEXT PRIMARY KEY, answer TEXT, by TEXT, at TEXT)")

    def said(self, day):
        """A day that is over, and for which nobody answered, does not count: no list was closed on it."""
        rows = self.database.rows("SELECT answer FROM working_days_said WHERE day = ?", [f"{day}"])
        return rows[0]["answer"] == YES if rows else False if day < self.today() else None

    def question(self):
        """True while nobody said if today is a working day for banks."""
        today = self.today()
        return today.weekday() < 5 and value(HOLIDAYS, today) is None and self.said(today) is None

    def answer(self, answer, by, job, now):
        """One click for the whole day, by the Payments Manager or the Head of Finance."""
        if job not in (PM, HF) or answer not in ANSWERS:
            raise NotThisPerson
        if value(HOLIDAYS, now) is not None:
            raise NotAllowed(say("not_here", now))
        with self.database.change() as db:
            if not db.execute("INSERT OR IGNORE INTO working_days_said VALUES (?, ?, ?, ?)", [f"{now.date()}", answer, by, f"{now:%Y-%m-%d %H:%M}"]).rowcount:
                raise NotAllowed(say("already_done", now))
            self.record.add(db, now, by, f"Working day for banks: {answer}", f"{now.date()}")

    def told_before(self):
        """The line for the Payments Manager, from some months before the end of the list until the next year is there."""
        today = self.today()
        end = self.ends(today)
        return say("holidays_end", today, day=in_words(end)) if today >= months_before(end, value("holidays_told_before", today)) else ""
