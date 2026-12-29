"""The four practice days with the practice bank and all people. Several tests use them."""
from helpers import ToolTest, on

from app import own
from app.lists import fingerprint
from app.moneyin import BOOK_IT

SENDERS = {
    4: [("5000.00", "D ODUYA", "60000002", "FW1002 ISA"), ("1500.00", "MRS M TILBROOK", "60000003", "FW1003 PENSION")],
    5: [("2000.00", "B ROTHWELL", "60000004", "TOP UP"), ("10000.00", "KESTREL MOTORS LTD", "60000005", "FW1024"), ("4000.00", "PELLWORTH INTERIORS LTD", "60000006", "FW1O34 DEPOSIT")],
    7: [("500.00", "D ODUYA", "60000002", "FW1002 ISA")],
}


class WeekTest(ToolTest):
    DAYS = None

    def senders(self):
        for day, rows in SENDERS.items():
            for pounds, name, number, reference in rows:
                self.plan("Money from a sender", day=f"2027-01-{day:02}", pounds=pounds, name=name, sort_code="ZZ-00-05", account_number=number, reference=reference)

    def mistakes(self):
        """What the bank and the fund managers do wrong in the practice mornings."""
        self.plan("Pay twice", payment="P-0006")
        self.plan("Another amount", payment="P-0007", pounds="1257.00")
        self.plan("Another account", payment="P-0009", sort_code="ZZ-00-02", account_number="10039559")
        self.plan("A line too few", payment="P-0010")
        self.plan("A returned payment", day="2027-01-06", payment="P-0008", text="ACCOUNT CLOSED")
        self.plan("A returned payment", day="2027-01-06", payment="P-0006", text="BANK CORRECTION PAID TWICE")
        self.plan("A charge", day="2027-01-06", pounds="12.50", reference="BANK CHARGE DEC")
        self.plan("A payment of its own", day="2027-01-06", pounds="750.00", name="J SMITH", sort_code="ZZ-00-05", account_number="60000007", reference="ONLINE TRF")
        self.plan("Another amount", payment="FUND NET", day="2027-01-06", pounds="14990.00")
        self.plan("Money from a sender", day="2027-01-07", pounds="10.00", name="Fund managers settlement", sort_code="ZZ-00-07", account_number="40000001", reference="FUND NET 0601")

    def release(self, day):
        """At 13:14 by the Payments Manager, when there is something to release."""
        self.go(f"2027-01-{day:02} 13:14")
        found = self.tool.lists.of_day(self.now.date())
        if found["count"]:
            self.tool.lists.release(found["number"], fingerprint(self.tool.lists.on(found["number"])), "payments", own.PM, self.now)
            self.go()

    def approve_own(self, *numbers):
        for number in numbers:
            self.tool.own.approve(number, "payments", own.PM, self.now)

    def monday(self):
        self.go()
        self.release(4)

    def tuesday(self):
        self.go("2027-01-05 08:05")
        self.approve_own("F-0001")
        self.go("2027-01-05 11:00")
        grace = self.tool.payments.all("client_id = 'FW1015'")[0]["number"]
        self.tool.checks.decide(grace, "Send it", "Only the spelling is different", "payments", self.now)
        self.release(5)

    def wednesday(self):
        self.go("2027-01-06 08:05")
        self.approve_own("F-0003")
        self.tool.own.approve("F-0004", "headfinance", own.HF, self.now)
        self.go("2027-01-06 10:00")
        self.book("B ROTHWELL", "FW1019")
        self.book("PELLWORTH INTERIORS LTD", "FW1034")
        self.release(6)

    def book(self, sender, client_id):
        line = self.tool.matching.lines("name = ?", [sender])[0]
        self.tool.money_in.decide(line["line"], BOOK_IT, client_id, "payments", own.PM, self.now)

    def week(self, until=8):
        """Until 08:05 on this day of January."""
        self.senders()
        self.mistakes()
        for day, step in ((5, self.monday), (6, self.tuesday), (7, self.wednesday)):
            if day <= until:
                step()
        self.go(f"2027-01-{until:02} 08:05")

    def line_from(self, name):
        return self.tool.matching.lines("name = ?", [name])[0]


__all__ = ["WeekTest", "on"]
