"""Policy admin's side of the link, for the tests: the stand-in of core admin behind a real address on this computer. It answers as the page "The link between payments and policy admin" says."""
import json
import threading
from datetime import datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import helpers  # noqa: F401, it knows where the app is

from app.exact import pence

KEY = "a-key-only-for-this-test-123"


def text(amount):
    return f"{Decimal(amount) / 100:.2f}"


class AdminDoor:
    def __init__(self, core):
        self.core, self.told, self.silent, self.change, self.cancelled = core, {}, False, None, set()
        door = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.reply(None)

            def do_POST(self):
                self.reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def reply(self, body):
                status, found = (401, {"error": "no key"}) if self.headers["Authorization"] != f"Bearer {KEY}" else (503, {}) if door.silent else door.answer(self.path, body)
                content = json.dumps(found).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=[0.02], daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def answer(self, path, body):
        if path == "/link/payments":
            found = self.now()
        elif path.startswith("/link/payments/days/"):
            day = path.rsplit("/", 1)[1]
            found = {"pots": {pot: text(held) for pot, held in self.core.pots(day).items()}, "fund_net": text(self.core.fund_net(day)), "charges_released": self.core.charges_run_on(day),
                     "charges": [[what, text(amount)] for what, amount in self.core.charges_in_the_pot(day)]}
        elif path == "/link/payments/events":
            if body.get("payment") in self.cancelled:
                return 409, {"done": False, "words": "This payment was cancelled here."}
            if body["id"] not in self.told:
                self.event(body)
                self.told[body["id"]] = body
            found = {"done": True}
        else:
            values = (body["client_id"], pence(body["amount"]), body["arrived"])
            given = self.core.money_in(body["line"], *values, body["sender"], self.at(body)) if path.endswith("/book") else self.core.money_in_answer(*values, body["line"])
            found = given._asdict() | {"answer": given.name}
            del found["name"]
        return 200, self.change(path, found) if self.change else found

    @staticmethod
    def at(body):
        return datetime.strptime(body["at"], "%Y-%m-%d %H:%M")

    def now(self):
        lists = {name: self.core.ask(f"SELECT * FROM {name}") for name in ("clients", "people", "accounts")}
        return {"payments": [row | {part: f"{row[part]:.2f}" for part in ("before_tax", "tax", "for_client")} | {"held": text(self.core.held_for(row["number"]))} for row in self.core.ready_for_payments()],
                "bank_accounts": [{"full_number": row.pop("account_number"), **row} for row in self.core.ask("SELECT * FROM bank_accounts WHERE state = 'Confirmed'")],
                "book_is_right": self.core.book_is_right(), "sending_stopped": self.core.sending_stopped()} | lists

    def event(self, body):
        core, at, kind = self.core, self.at(body), body["event"]
        if kind == "released":
            pass  # from now on nobody there can cancel it
        elif kind == "sent":
            core.sent(body["payment"], at)
        elif kind == "refused":
            core.refused(body["payment"], at, body["text"])
        elif kind == "came_back":
            core.came_back(body["payment"], at, body["kind"])
        elif kind == "return_reason":
            core.return_reason(body["payment"], core.payment(body["payment"])["client_id"], at, body["kind"])
        elif kind == "not_paid":
            core.not_paid(body["payment"], pence(body["amount"]), body["difference"], at)
        elif kind == "moved":
            core.moved(body["pot"], pence(body["amount"]), at, body["what"], body["payment"])
        elif kind == "relief":
            core.relief_arrived(body["line"], [(client, pence(amount)) for client, amount in body["parts"]], at)
        else:
            core.task(at, body["team"], body["client_id"], body["text"], body["id"])
