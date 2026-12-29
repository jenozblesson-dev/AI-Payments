"""Working days in England. The same rules as in core admin and the complaints agent.

The bank holidays are a rule with one list for each year. After the last year stands an empty entry, which means "not known yet".
"""
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from app.rules import RULES, SETTINGS, value

HOLIDAYS = "bank_holidays_england"


class NotKnownYet(ValueError):
    """The list of bank holidays has no answer for this day. Only what needs this day waits."""


class Days:
    """Counts working days with the list. The tool has a calendar of its own, which also knows what a person said after the end of the list."""

    def said(self, day):
        """Yes, no, or None when nobody said it."""
        return None

    def is_working_day(self, day):
        if day.weekday() > 4:
            return False
        holidays = value(HOLIDAYS, day)
        found = self.said(day) if holidays is None else f"{day}" not in holidays
        if found is None:
            raise NotKnownYet(f"{day}")
        return found

    def may_be_working_day(self, day):
        """Also true for a day that is not known yet."""
        try:
            return self.is_working_day(day)
        except NotKnownYet:
            return True

    def add_working_days(self, day, count):
        """The day itself is day 0. A minus counts back."""
        step = timedelta(1 if count >= 0 else -1)
        for _ in range(abs(count)):
            day += step
            while not self.is_working_day(day):
                day += step
        return day

    def add_if_known(self, day, count):
        """None when it needs a day that is not known yet."""
        try:
            return self.add_working_days(day, count)
        except NotKnownYet:
            return None

    def next_working_day(self, day):
        return self.add_working_days(day, 1)

    def next_possible_day(self, day):
        """The next working day, or an earlier one that is not known yet."""
        day += timedelta(1)
        while not self.may_be_working_day(day):
            day += timedelta(1)
        return day

    def last_working_day(self, day):
        """The day itself, or the last working day before it."""
        return day if self.is_working_day(day) else self.add_working_days(day, -1)

    def last_if_known(self, day):
        """None when this day or one on the way back is not known yet."""
        try:
            return self.last_working_day(day)
        except NotKnownYet:
            return None

    def working_days(self, first, last):
        """Every working day from the first to the last, both included. A day that is not known yet does not count."""
        return [day for day in days_between(first, last) if self.may_be_working_day(day) and (value(HOLIDAYS, day) is not None or self.said(day))]

    @staticmethod
    def ends(today):
        """The last day of the list. After that day it stays the same until a new year is added."""
        empty = [date.fromisoformat(entry["from"]) for entry in RULES[HOLIDAYS]["values"] if entry["value"] is None and entry["from"]]
        now = [day for day in empty if day <= today and value(HOLIDAYS, today) is None]
        return (max(now) if now else min(day for day in empty if day > today)) - timedelta(1)


LISTED = Days()  # only the list, without what a person said
is_working_day, add_working_days, next_working_day = LISTED.is_working_day, LISTED.add_working_days, LISTED.next_working_day


def days_between(first, last):
    return [first + timedelta(n) for n in range((last - first).days + 1)]


def months_before(day, count):
    """The same day of an earlier month, or its last day when that month is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 - count, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def at(day, clock):
    """A day, and a time from the rules or from the settings, such as list_closes."""
    return datetime.combine(day, time.fromisoformat(SETTINGS[clock] if clock in SETTINGS else value(clock, day)))


def in_words(day):
    return f"{day.day} {day:%B %Y}"


def when_in_words(moment):
    return f"{in_words(moment)} at {moment:%H:%M}"
