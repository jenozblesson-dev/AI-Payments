"""The one folder that the tool and the bank share. They only put files into it and take them out, as with a real bank.

to-bank:   practice-time.txt, names-NUMBER.csv (is this the right name?), list-NUMBER.csv, fund-net-DAY.csv, plan-*.csv (mistakes for the practice bank)
from-bank: practice-time.txt, names-NUMBER.csv, answer-NUMBER.csv, clients-DAY.csv, fernhaven-DAY.csv
"""
import csv
import os
import secrets
import time
from datetime import datetime

from app.exact import money
from app.rules import SETTINGS

LIST = ("List", "Payment", "From account", "Pounds", "Name", "Sort code", "Account number", "Reference")
PLAN = ("Day", "Mistake", "Payment", "Pounds", "Name", "Sort code", "Account number", "Reference", "Text")
TIME = "practice-time.txt"


def plain(pence):
    return money(pence).replace(",", "")


class FileRefused(Exception):
    """The computer refused a file, also after some seconds. It says nothing about what a person may do."""


def patiently(work):
    """Windows refuses a file for a moment while another program has it open. So it is tried again for some seconds."""
    end = time.monotonic() + SETTINGS["seconds_for_a_refused_file"]
    while True:
        try:
            return work()
        except (FileNotFoundError, FileExistsError):  # waiting does not help
            raise
        except OSError as problem:
            if time.monotonic() >= end:
                raise FileRefused(f"{problem.strerror}") from problem
            time.sleep(0.05)


def save(file, text):
    """Nobody ever sees half a file."""
    half = file.with_name(f"{file.name}.half")

    def write():
        half.write_text(text, encoding="utf-8", newline="")
        os.replace(half, file)
    patiently(write)


def read(file):
    def rows():
        with open(file, newline="", encoding="utf-8") as opened:
            return list(csv.DictReader(opened))
    return patiently(rows)


class Exchange:
    def __init__(self, folder):
        self.to, self.back = folder / "to-bank", folder / "from-bank"
        self.to.mkdir(parents=True, exist_ok=True)
        self.back.mkdir(exist_ok=True)
        if not (self.to / "exchange-id.txt").exists():
            self._write("exchange-id.txt", secrets.token_hex(8))

    def _write(self, name, text):
        save(self.to / name, text)

    def _write_once(self, name, heading, rows):
        """A file that is there already is never written again."""
        if (self.to / name).exists():
            return False
        self._write(name, "".join(",".join(f'"{cell}"' if "," in f"{cell}" else f"{cell}" for cell in row) + "\r\n" for row in [heading, *rows]))
        return True

    def write_time(self, now):
        text = f"{now:%Y-%m-%dT%H:%M}"
        if not (self.to / TIME).exists() or (self.to / TIME).read_text() != text:
            self._write(TIME, text)

    def wait_for_bank(self, now, seconds):
        """True when the bank has done its work up to this moment."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if datetime.fromisoformat((self.back / TIME).read_text().strip()) >= now.replace(second=0, microsecond=0):
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.05)
        return False

    def ask_name(self, number, name, sort_code, account_number):
        self._write_once(f"names-{number}.csv", ("Question", "Name", "Sort code", "Account number"), [(number, name, sort_code, account_number)])

    def name_answer(self, number):
        file = self.back / f"names-{number}.csv"
        return read(file)[0]["Answer"] if file.exists() else None

    def send_list(self, number, rows):
        return self._write_once(f"list-{number}.csv", LIST, rows)

    def answers(self, number):
        file = self.back / f"answer-{number}.csv"
        return read(file) if file.exists() else []

    def fund_net(self, day, pence):
        self._write_once(f"fund-net-{day}.csv", ("Day", "Pounds"), [(day, plain(pence))])

    def plan(self, **mistake):
        """A mistake for the practice bank to make. Only the Tests page uses this."""
        self._write_once(f"plan-{len(list(self.to.glob('plan-*.csv'))):03}.csv", PLAN, [[mistake.get(name.lower().replace(" ", "_"), "") for name in PLAN]])

    def paid_in(self):
        """The practice function: money that a client paid in today, one file for each payment."""
        return [read(file) for file in sorted(self.back.glob("paid-in-*.csv"))]

    def day_file(self, account, day):
        file = self.back / f"{account}-{day}.csv"
        return file if file.exists() else None
