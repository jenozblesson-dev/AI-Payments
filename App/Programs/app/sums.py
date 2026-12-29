"""The sums and dates of our own payments. Ordinary code, exact to the penny."""
from datetime import date, timedelta

from app.dates import LISTED
from app.exact import pence
from app.rules import value


def tax_month(day):
    """The first and the last day of the tax month of this day."""
    begins = value("tax_month_begins", day)
    first = day.replace(day=begins) if day.day >= begins else _month_before(day).replace(day=begins)
    return first, _month_after(first).replace(day=begins) - timedelta(1)


def _month_before(day):
    return date(day.year - (day.month == 1), (day.month - 2) % 12 + 1, 1)


def _month_after(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def tax_due(month_end, days=LISTED):
    """HMRC must have the tax by a day of the month, or on the last working day before. None when the list of bank holidays ends before that day."""
    return days.last_if_known(month_end.replace(day=value("hmrc_by", tax_month(month_end)[0])))


def tax_of(sent, month_end):
    """The tax of all payment numbers that were sent in this tax month: [(day of sending, pence)]. Each number counts once."""
    first, last = tax_month(month_end)
    return sum(tax for day, tax in sent if first <= day <= last)


def send_back_on(arrived, days=LISTED):
    """None when a day on the way is not known yet."""
    return days.add_if_known(arrived, value("return_unknown", arrived))


def tax_relief(paid, arrived):
    """One part of what the client paid. Rounded to the nearest penny."""
    share = value("relief_share", tax_month(arrived)[0])
    return (2 * paid + share) // (2 * share)


def top_up_needed(effects):
    """Only the differences where the bank holds too little. An amount too much never makes it smaller."""
    return -sum(effect for effect in effects if effect < 0)


def smallest_claim(month_end):
    return pence(value("relief_claim_from", tax_month(month_end)[0]))
