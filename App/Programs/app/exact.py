"""Exact amounts. In the files of this tool, every amount is a whole number of pence, so the computer never rounds one."""
from decimal import Decimal


class NotExact(ValueError):
    pass


def pence(pounds):
    """2500, Decimal("8047.33") or "8,047.33" becomes pence. Anything finer than a penny is refused."""
    if isinstance(pounds, bool) or not isinstance(pounds, (Decimal, int, str)):
        raise NotExact(f"{pounds!r} is not an exact amount")
    count = Decimal(pounds.replace(",", "") if isinstance(pounds, str) else pounds) * 100
    if count != count.to_integral_value():
        raise NotExact(f"{pounds} has more than 2 decimal places")
    return int(count)


def from_sheet(cell):
    """A spreadsheet gives 8047.33 as a number of the computer. Its text form is exact."""
    return pence(str(cell or 0))


def money(amount):
    """Pence as 8,047.33."""
    return f"{Decimal(amount) / 100:,.2f}"


def pounds(amount):
    return f"{money(amount)} pounds"
