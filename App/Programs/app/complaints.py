"""A small stand-in for the complaints agent. It gives the approved compensation, and takes Sent and Came back."""
import json
from datetime import datetime

from app.core import CANCELLED, CAME_BACK, DAYS, READY, REFUSED, SENT  # noqa: F401
from app.database import Database
from app.exact import pence


class ComplaintsAgent:
    def __init__(self, file, days=None):
        self.database = Database(file)
        self.database.make("CREATE TABLE IF NOT EXISTS compensation (complaint TEXT PRIMARY KEY, client_id TEXT, amount INTEGER, approvals TEXT, state TEXT, told_at TEXT)")
        self.days = json.loads(DAYS.read_text(encoding="utf-8")) if days is None else days

    def approve(self, complaint, client_id, amount, approvals):
        rows = [{"by": by, "role": role, "at": f"{at}"} for by, role, at in approvals]
        with self.database.change() as db:
            db.execute("INSERT OR IGNORE INTO compensation VALUES (?, ?, ?, ?, ?, NULL)", [complaint, client_id, amount, json.dumps(rows), READY])

    def ready_for_payments(self):
        return [row | {"approvals": json.loads(row["approvals"])} for row in self.database.rows("SELECT * FROM compensation ORDER BY rowid")]

    def payment(self, complaint):
        return next((row for row in self.ready_for_payments() if row["complaint"] == complaint), None)

    def tell(self, complaint, state, at):
        with self.database.change() as db:
            db.execute("UPDATE compensation SET state = ?, told_at = ? WHERE complaint = ?", [state, f"{at:%Y-%m-%d %H:%M}", complaint])

    def play(self, now):
        for step in self.days:
            if step["what"] == "Compensation" and datetime.strptime(step["at"], "%Y-%m-%d %H:%M") <= now:
                self.approve(step["complaint"], step["client"], pence(step["pounds"]), [tuple(approval) for approval in step["approvals"]])
