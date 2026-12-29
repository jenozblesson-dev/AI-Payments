"""The state of a payment in plain words. The pages and the test report use the same words."""
from app import payments as p
from app.pages import day



def progress(payment):
    """What everybody with group D may know: sent, came back, or not yet, and when."""
    if payment["state"] == p.SENT:
        return f"Sent on {day(payment['sent_on'])}"
    if payment["state"] == p.CAME_BACK:
        return f"Came back on {day(payment['came_back_on'])}"
    return {p.ON_HOLD: "On hold", p.CANCELLED: "Cancelled", p.REFUSED: "The bank refused it"}.get(payment["state"], "Not sent yet")


def state_words(payment):
    if payment["state"] in (p.SENT, p.CAME_BACK):
        return progress(payment)
    if payment["state"] == p.WAITS:
        return f"Waits until {day(payment['waits_until'])}" if payment["waits_until"] else "Waits for the bank"
    return payment["state"]
