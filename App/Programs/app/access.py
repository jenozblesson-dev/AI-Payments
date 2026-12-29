"""Who may see what: one table. It goes by a person's job, so a change of job counts at once.

D  that a client's payment was sent, came back or arrived, and when      U  lists, checks, warnings, releases, our own payments
Q  a client's bank account                                               V  bank lines, senders, differences, balances
W  what was done alone, second checks, switches
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Access:
    groups: frozenset = frozenset()
    one_at_a_time: bool = False  # the Data Protection Officer looks at one person, and never at a list
    full_numbers: bool = False  # the full number of a bank account
    last_4: bool = False  # the last 4 digits of an account in a bank line
    only_compensation: bool = False  # complaint handlers see U for compensation only


def _may(groups, **more):
    return Access(frozenset(groups), **more)


SERVICE, READER, AML = _may("DQ"), _may("D"), _may("DQUV", last_4=True)
COMPLAINTS = _may("DU", only_compensation=True)
NOTHING = Access()

JOBS = {
    "Payments Manager": _may("DQUVW", full_numbers=True, last_4=True),
    "Head of Finance": _may("DQUVW", last_4=True),
    "New joiner in Customer Services": SERVICE,
    "Customer Services adviser": SERVICE,
    "Customer Services team leader": SERVICE,
    "Client Care desk lead": SERVICE,
    "Head of Customer Services": SERVICE,
    "New Business adviser": READER,
    "Head of New Business": READER,
    "Complaint handler": COMPLAINTS,
    "Complaints Manager": COMPLAINTS,
    "AML Analyst": AML,
    "Senior AML Analyst and deputy MLRO": AML,
    "Money Laundering Reporting Officer (MLRO)": AML,
    "Head of Compliance": _may("DUVW"),
    "Data Protection Officer": _may("DQUV", one_at_a_time=True, last_4=True),
}


def of(account):
    """A job that is not in the table sees nothing."""
    return JOBS.get(account["job"], NOTHING)
