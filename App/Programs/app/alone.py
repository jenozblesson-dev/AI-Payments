"""What the tool did alone, what it suggested, the second checks and the two switches. A person can check them later.

One question comes before each thing done alone: may(job). Today it looks at the switch of the job.
"""
from datetime import date

from app.dates import LISTED
from app.rules import VERSION, value
from app.texts import say

BOOK, READ, LIST, STOP = "PAY-1", "PAY-2", "PAY-3", "PAY-4"
ALONE, SUGGESTED = "Alone", "Suggested"
RULE, MODEL, BOTH = "Fixed rule", "AI model", "Both"
MADE_BY = {BOOK: RULE, READ: MODEL, LIST: BOTH, STOP: RULE}
BOOKING, READING = "Booking alone", "Reading by the AI"
SWITCH_OF = {BOOK: BOOKING, READ: READING}  # PAY-4 has none, so stopping is always allowed
WHY_ON = ("The cause was put right and tested", "The check was wrong", "It was a test")
RIGHT, WRONG = "Right", "Wrong"
MISTAKES = ("Wrong client", "Should have gone to a person", "Money or bank account wrong", "Told something to the wrong person", "Wrong detail", "Something missing", "Wrong words", "Too late", "Other")
NEEDED, NOT_NEEDED = "Needed", "Not needed"


class NotPossible(Exception):
    """The message is shown to the person."""


class Alone:
    def __init__(self, database, record, days=LISTED):
        self.database, self.record, self.days = database, record, days
        database.make("""CREATE TABLE IF NOT EXISTS done_alone (number INTEGER PRIMARY KEY, how TEXT, job TEXT, made_by TEXT, model TEXT, rules TEXT, at TEXT, what TEXT, item TEXT,
            source TEXT, checks TEXT, second_check TEXT, second_due TEXT, second_by TEXT, second_at TEXT, mistake TEXT, undone TEXT DEFAULT 'No',
            opened_at TEXT, decision TEXT, decided_by TEXT, decided_at TEXT)""",
                      "CREATE TABLE IF NOT EXISTS switches (row INTEGER PRIMARY KEY, switch TEXT, state TEXT, by TEXT, at TEXT, reason TEXT)")

    # The one question

    def may(self, job):
        return job not in SWITCH_OF or self.is_on(SWITCH_OF[job])

    def is_on(self, switch):
        rows = self.database.rows("SELECT state FROM switches WHERE switch = ? ORDER BY row DESC LIMIT 1", [switch])
        return not rows or rows[0]["state"] == "On"

    def turn(self, switch, on, by, now, reason=""):
        if switch not in SWITCH_OF.values():
            raise NotPossible(say("no_such_switch", now))
        if on and reason not in WHY_ON:
            raise NotPossible(say("choose_why_on", now))
        if on == self.is_on(switch):
            return
        with self.database.change() as db:
            db.execute("INSERT INTO switches (switch, state, by, at, reason) VALUES (?, ?, ?, ?, ?)", [switch, "On" if on else "Off", by, f"{now:%Y-%m-%d %H:%M}", reason if on else ""])
            self.record.add(db, now, by, f"{switch}: switched {'on' if on else 'off'}", why=reason if on else "")

    def uses(self):
        return self.database.rows("SELECT * FROM switches ORDER BY row DESC")

    # The lines. Each number is given only when its line is saved, so there is never a gap

    def _add(self, db, how, job, now, what, item, source, **more):
        number = db.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM done_alone").fetchone()[0]
        row = {"number": number, "how": how, "job": job, "made_by": MADE_BY[job], "model": None, "rules": VERSION, "at": f"{now:%Y-%m-%d %H:%M}", "what": what, "item": item, "source": source} | more
        db.execute(f"INSERT INTO done_alone ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        return number

    def done(self, db, job, now, what, item, source, checks):
        """The first line that was booked alone, and then one in every few, needs a second check soon."""
        second = job == BOOK and db.execute("SELECT COUNT(*) FROM done_alone WHERE job = ? AND how = ?", [job, ALONE]).fetchone()[0] % value("second_check_every", now) == 0
        return self._add(db, ALONE, job, now, what, item, source, checks=checks, second_check=NEEDED if second else NOT_NEEDED,
                         second_due=self._due(f"{now.date()}") if second else None)

    def _due(self, day):
        """The last day for the second check. None when it is not known yet: then it is worked out again with each look."""
        found = self.days.add_if_known(date.fromisoformat(day), value("second_check_within", day))
        return found and f"{found}"

    def suggest(self, db, job, now, what, item, source, model=None):
        return self._add(db, SUGGESTED, job, now, what, item, source, model=model)

    def opened(self, db, job, items, now):
        """The last time that the page was opened before the decision."""
        db.executemany("UPDATE done_alone SET opened_at = ? WHERE how = ? AND job = ? AND item = ? AND decision IS NULL", [[f"{now:%Y-%m-%d %H:%M:%S}", SUGGESTED, job, item] for item in items])

    def decided(self, db, job, item, decision, by, now, opened_at=None):
        """What the person did with a suggestion: taken, changed (to what) or not used. opened_at is known already when the page saved it itself."""
        db.execute("UPDATE done_alone SET decision = ?, decided_by = ?, decided_at = ?, opened_at = COALESCE(?, opened_at) WHERE how = ? AND job = ? AND item = ? AND decision IS NULL",
                   [decision, by, f"{now:%Y-%m-%d %H:%M:%S}", opened_at, SUGGESTED, job, item])

    def second_check(self, number, result, mistake, by, now):
        if result not in (RIGHT, WRONG) or (result == WRONG and mistake not in MISTAKES):
            raise NotPossible(say("choose_mistake", now))
        with self.database.change() as db:
            if not db.execute("UPDATE done_alone SET second_check = ?, mistake = ?, second_by = ?, second_at = ? WHERE number = ? AND second_check = ?",
                              [result, mistake if result == WRONG else None, by, f"{now:%Y-%m-%d %H:%M}", number, NEEDED]).rowcount:
                raise NotPossible(say("already_done", now))
            self.record.add(db, now, by, f"Second check: {result}", f"{number}", mistake=mistake if result == WRONG else "")

    def all(self, where="1", values=()):
        return self.database.rows(f"SELECT * FROM done_alone WHERE {where} ORDER BY number DESC", values)

    def second_checks_open(self):
        return [row | {"second_due": row["second_due"] or self._due(row["at"][:10])} for row in self.all("second_check = ?", [NEEDED])]
