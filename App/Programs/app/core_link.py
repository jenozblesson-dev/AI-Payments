"""Core admin itself, over its link. It has the same questions as the stand-in in core.py, so the rest of the tool does not know the difference.

What happened at the bank is saved here first and then told, in the order in which it happened. While something waits, nothing is read, because the money book there would not be right yet.
Everything but a clear and complete answer counts as none: then nothing is sent, and the next look tries it again. Core admin tells the CRM, so this tool does not.
"""
import http.client
import json
import logging
import os
import threading
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from app.core import FINE, READY, Answer, CoreAdminAway
from app.database import Database
from app.exact import money, pence

KEY = "FERNHAVEN_CORE_ADMIN_KEY_PAYMENTS"  # made new at each start by whoever starts the tools. Never saved, shown or logged
FILE = "core-admin-link.sqlite"
ROAD = "/link/payments"
WAIT, KEEP = 5, 1  # seconds: for an answer, and how long an answer counts
CLOSED = ("Closed", "Closed, never opened")
FIELDS = {"payments": ("number", "replaces", "kind", "client_id", "account", "name", "sort_code", "full_number", "before_tax", "tax", "for_client", "same_day", "state", "approvals", "asked_on", "held"),
          "clients": ("client_id", "name", "type", "product"), "people": ("client_id", "role", "name"), "bank_accounts": ("client_id", "name", "sort_code", "full_number", "confirmed_on", "usable_from"),
          "accounts": ("number", "client_id", "product", "status", "monthly", "took_money")}


def exact(amount):
    return money(amount).replace(",", "")


def from_the_environment(folder, address):
    """The key is taken out of the environment, so that no program that this tool starts gets it. Without a key there is no answer, and the stand-in is never used in silence."""
    ours = Database(folder / "payments.sqlite")
    used = ours.rows("SELECT 1 FROM sqlite_master WHERE name = 'payments'")  # a new folder has no table yet
    if used and not (folder / FILE).exists() and ours.rows("SELECT 1 FROM payments WHERE source = 'Core admin' LIMIT 1"):
        raise SystemExit("This folder holds practice payments of the stand-in, with the same numbers as the real ones. Start with a new app-data folder.")
    return JoinedCore(folder / FILE, address, os.environ.pop(KEY, ""))


class JoinedCore:
    def __init__(self, file, address, key, keep=KEEP):
        self.place, self._key, self.keep, self.kept, self.one_at_a_time = urlsplit(address), key, keep, None, threading.RLock()
        self.database = Database(file)
        self.database.make("CREATE TABLE IF NOT EXISTS events (row INTEGER PRIMARY KEY, id TEXT UNIQUE, body TEXT, told INTEGER DEFAULT 0, words TEXT)")

    # The road

    def _ask(self, road, body=None):
        line = http.client.HTTPConnection(self.place.hostname, self.place.port, timeout=WAIT)
        try:
            line.request("GET" if body is None else "POST", f"{ROAD}{road}", None if body is None else json.dumps(body), {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"})
            answer = line.getresponse()
            content = answer.read()
            if answer.status not in (200, 409):  # 409: it does not fit the book there
                raise ValueError(f"answer {answer.status}")
            return json.loads(content)
        except (OSError, http.client.HTTPException, ValueError) as problem:
            logging.warning("Core admin gave no answer to %s: %s", road.split("/")[1] if road else "the whole list", problem if isinstance(problem, ValueError) and body is None else type(problem).__name__)
            raise CoreAdminAway from None
        finally:
            line.close()

    def _read(self, shape, road, body=None):
        """Tells first what waits, then asks. shape gives the answer in the form of this tool."""
        with self.one_at_a_time:
            self.tell()
            found = self._ask(road, body)
            try:
                return shape(found)
            except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation):
                logging.warning("The answer of core admin is not in the agreed form")
                raise CoreAdminAway from None

    def tell(self):
        with self.one_at_a_time:
            for row in self.database.rows("SELECT row, body FROM events WHERE NOT told ORDER BY row"):
                answer = self._ask("/events", json.loads(row["body"]))
                if not isinstance(answer, dict) or not isinstance(answer.get("done"), bool):
                    raise CoreAdminAway
                with self.database.change() as db:
                    db.execute("UPDATE events SET told = 1, words = ? WHERE row = ?", [None if answer["done"] else f"{answer.get('words')}", row["row"]])
                self.kept = None

    def _event(self, name, about, at, **more):
        """The same event twice is one event, here and there."""
        with self.one_at_a_time:
            with self.database.change() as db:
                db.execute("INSERT OR IGNORE INTO events (id, body) VALUES (?, ?)", [f"{name} {about}", json.dumps({"id": f"{name} {about}", "event": name, "at": f"{at:%Y-%m-%d %H:%M}"} | more)])
            try:
                self.tell()
            except CoreAdminAway:
                pass  # it is saved, and goes before the next question

    # What it gives

    def _now(self):
        with self.one_at_a_time:
            if not self.kept or time.monotonic() - self.kept[0] > self.keep:
                self.kept = None
                found = self._read(self._shape, "")
                self.kept = time.monotonic(), found
            return self.kept[1]

    @staticmethod
    def _shape(found):
        lists = {name: [{field: row[field] for field in fields} for row in found[name]] for name, fields in FIELDS.items()}
        for row in lists["payments"]:
            row |= {part: Decimal(row[part]) for part in ("before_tax", "tax", "for_client")} | {"held": pence(row["held"])}
            for part in ("before_tax", "tax", "for_client"):
                pence(row[part])
        for row in lists["bank_accounts"]:
            row["account_number"] = row.pop("full_number")
        flags = {name: found[name] for name in ("book_is_right", "sending_stopped")}
        if not all(isinstance(flag, bool) for flag in flags.values()):
            raise ValueError
        return lists | flags

    def _some(self, name, **which):
        return [dict(row) for row in self._now()[name] if all(row[field] == value for field, value in which.items())]

    def client(self, client_id):
        return next(iter(self._some("clients", client_id=client_id)), None)

    def clients(self):
        return sorted(self._some("clients"), key=lambda row: row["client_id"])

    def people(self, client_id):
        return [{"role": row["role"], "name": row["name"]} for row in self._some("people", client_id=client_id)]

    def names_of(self, client_id):
        client = self.client(client_id)
        names = [client["name"]]
        if client["type"] in ("Individual", "Joint clients"):
            names += [row["name"] for row in self.people(client_id) if row["role"] == "Client"]
        return list(dict.fromkeys(names + [row["name"] for row in self._some("bank_accounts", client_id=client_id)]))

    def account(self, client_id):
        """An account that is not closed comes first."""
        return next(iter(sorted(self._some("accounts", client_id=client_id), key=lambda row: (row["status"] in CLOSED, row["number"]))), None)

    def bank_account(self, client_id):
        return next(iter(self._some("bank_accounts", client_id=client_id)[::-1]), None)

    def holders(self, sort_code, account_number):
        return sorted({row["client_id"] for row in self._some("bank_accounts", sort_code=sort_code, account_number=account_number)})

    def ready_for_payments(self):
        return self._some("payments")

    def one(self, number):
        return next(iter(self._some("payments", number=number)), None)

    def held_for(self, number):
        found = self.one(number)
        return found["held"] if found else 0

    def book_is_right(self):
        return self._now()["book_is_right"]

    def sending_stopped(self):
        return self._now()["sending_stopped"]

    def _day(self, day):
        return self._read(lambda found: {"pots": {pot: pence(found["pots"][pot]) for pot in ("cash", "going_out", "tax", "charges")}, "fund_net": pence(found["fund_net"]),
                                         "charges_released": bool(found["charges_released"]), "charges": [(what, pence(amount)) for what, amount in found["charges"]]}, f"/days/{date.fromisoformat(f'{day}')}")

    def pots(self, day):
        return self._day(day)["pots"]

    def fund_net(self, day):
        return self._day(day)["fund_net"]

    def charges_run_on(self, day):
        return self._day(day)["charges_released"]

    def charges_in_the_pot(self, day):
        return self._day(day)["charges"]

    # Money that came in

    def _money_in(self, road, line, client_id, amount, arrived, **more):
        found = self._read(lambda found: Answer(f"{found['answer']}", f"{found['words']}"), f"/money-in/{road}", {"line": line, "client_id": client_id, "amount": exact(amount), "arrived": f"{arrived}"} | more)
        if found.name == FINE:
            self.kept = None
        return found

    def money_in_answer(self, client_id, amount, arrived, line=None):
        return self._money_in("check", line, client_id, amount, arrived)

    def money_in(self, line, client_id, amount, arrived, sender, at):
        return self._money_in("book", line, client_id, amount, arrived, sender=sender, at=f"{at:%Y-%m-%d %H:%M}")

    # What it is told

    def released(self, number, at):
        """Asked for each payment just before the list goes to the bank. After a yes, nobody there can cancel it any more. Without an answer nothing goes."""
        self.kept = None
        if self.one(number)["state"] != READY:
            return False
        refused = self.database.rows("SELECT COUNT(*) AS tries FROM events WHERE id LIKE ? AND words IS NOT NULL", [f"released {number} %"])[0]["tries"]
        name = f"{number} {refused + 1}"  # a new question after each no
        self._event("released", name, at, payment=number)
        self.tell()
        return self.database.rows("SELECT words FROM events WHERE id = ?", [f"released {name}"])[0]["words"] is None

    def not_taken(self):
        """What core admin said when something that happened does not fit its book. People have to look at it, so it is not told again."""
        return [row["words"] for row in self.database.rows("SELECT words FROM events WHERE words IS NOT NULL AND id NOT LIKE 'released %' ORDER BY row")]

    def sent(self, number, at):
        self._event("sent", number, at, payment=number)

    def refused(self, number, at, text):
        self._event("refused", number, at, payment=number, text=text)

    def came_back(self, number, at, kind):
        self._event("came_back", number, at, payment=number, kind=kind)

    def return_reason(self, number, client_id, at, kind):
        self._event("return_reason", f"{number} {kind}", at, payment=number, kind=kind)

    def not_paid(self, number, amount, difference, at):
        self._event("not_paid", difference, at, payment=number, amount=exact(amount), difference=difference)

    def moved(self, pot, amount, at, what, payment):
        self._event("moved", f"{pot} {payment}", at, pot=pot, amount=exact(amount), what=what, payment=payment)

    def relief_arrived(self, line, parts, at):
        self._event("relief", line, at, line=line, parts=[[client_id, exact(amount)] for client_id, amount in parts])

    def task(self, at, team, client_id, text, line=None):
        self._event("task", line or f"{at:%Y-%m-%d %H:%M} {client_id} {text}", at, team=team, client_id=client_id, text=text)

    def play(self, now):
        """Nothing: core admin has its own people and its own clock."""
