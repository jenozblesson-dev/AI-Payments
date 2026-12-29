"""Stop all sending, and start it again. One person or the code can stop. Only the Payments Manager and the Head of Finance together can start."""
import json

from app.own import NotThisPerson
from app.rules import value

WHAT_WAS_DONE = ("The bank confirmed it was its mistake", "The money is back", "The account was changed back")


def who_starts(day):
    """The two jobs that stop by hand, and that start again together."""
    return value("started_again_by", day)


class Stops:
    def __init__(self, database, record):
        self.database, self.record = database, record
        database.make("CREATE TABLE IF NOT EXISTS stops (row INTEGER PRIMARY KEY, at TEXT, by TEXT, reasons TEXT, agreed TEXT, ended_at TEXT)")

    def now(self):
        """The stop that counts now, or None."""
        rows = self.database.rows("SELECT * FROM stops WHERE ended_at IS NULL")
        return rows[0] | {"reasons": json.loads(rows[0]["reasons"]), "agreed": json.loads(rows[0]["agreed"])} if rows else None

    def stop(self, db, at, by, reason):
        """A second reason joins the stop that is there, and an agreement to start again falls away."""
        stop = db.execute("SELECT * FROM stops WHERE ended_at IS NULL").fetchone()
        if stop:
            db.execute("UPDATE stops SET reasons = ?, agreed = '{}' WHERE row = ?", [json.dumps(json.loads(stop["reasons"]) + [reason]), stop["row"]])
        else:
            db.execute("INSERT INTO stops (at, by, reasons, agreed) VALUES (?, ?, ?, '{}')", [f"{at:%Y-%m-%d %H:%M}", by, json.dumps([reason])])
        self.record.add(db, at, by, "All sending stopped", why=reason)

    def start_again(self, at, by, job, what_was_done):
        """Gives True when both have agreed and sending is on again."""
        if job not in who_starts(at) or what_was_done not in WHAT_WAS_DONE:
            raise NotThisPerson
        with self.database.change() as db:
            stop = db.execute("SELECT * FROM stops WHERE ended_at IS NULL").fetchone()
            if not stop:
                return True
            agreed = json.loads(stop["agreed"]) | {job: [by, what_was_done]}
            over = len(agreed) == len(who_starts(at))
            db.execute("UPDATE stops SET agreed = ?, ended_at = ? WHERE row = ?", [json.dumps(agreed), f"{at:%Y-%m-%d %H:%M}" if over else None, stop["row"]])
            self.record.add(db, at, by, "Sending switched on again" if over else "Agreed to switch sending on again", why=what_was_done)
        return over
