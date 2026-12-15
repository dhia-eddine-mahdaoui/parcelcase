"""Policy decisions depend on immutable facts. Customer text cannot authorize a remedy."""

from datetime import timedelta

from .intent import infer

ROUTES = {
    "verify": (
        "Verify ownership",
        "Escalate for verification",
        "Before I share delivery details, please contact us through the account used to place this order.",
    ),
    "missing": (
        "Evidence missing",
        "Request a manual lookup",
        "I’m sorry your parcel hasn’t arrived. I need to check the shipment records before I can confirm its status.",
    ),
    "specialist": (
        "Specialist review",
        "Route to support",
        "Thanks for getting in touch. I’d like a teammate to check this request before we suggest a next step.",
    ),
    "prior": (
        "Prior remedy",
        "Review existing remedy",
        "I’m sorry this is still unresolved. I’ll check the existing resolution before suggesting another step.",
    ),
    "high": (
        "High value",
        "Request lead review",
        "I’m sorry you haven’t received your order. This shipment needs an additional review before we can confirm the next step.",
    ),
    "trace": (
        "Delivery disputed",
        "Prepare carrier trace",
        "I’m sorry you can’t locate your parcel. {carrier} recorded a delivery scan on {date}. That scan alone doesn’t confirm you received it. Could you confirm whether anyone else at the address accepted it?",
    ),
    "wait": (
        "Recent delivery scan",
        "Schedule a recheck",
        "I’m sorry the parcel isn’t there. {carrier} recorded a delivery scan on {date}. Please check with anyone who may have accepted it. We can review this again after {deadline}.",
    ),
    "delay": (
        "Tracking stalled",
        "Prepare carrier trace",
        "I’m sorry for the delay. The last update from {carrier} was on {date}. We need to check with the carrier before we can give you a delivery estimate.",
    ),
    "moving": (
        "In transit",
        "Schedule a recheck",
        "The latest {carrier} update was on {date}. I’m sorry the delivery is taking longer than expected. We can review the tracking again after {deadline}.",
    ),
    "exception": (
        "Delivery exception",
        "Route to logistics",
        "I’m sorry your order didn’t arrive as expected. {carrier} reported a delivery exception on {date}. We need to confirm the next step with the shipping team.",
    ),
}


def decide(ticket, order, tracker, now):
    ai = infer(ticket.message.body_text)
    scan = tracker.tracking_details[-1] if tracker else None
    due = None
    refs = [f"Message {ticket.message.id}"]

    def result(key, why, show=True):
        title, action, draft = ROUTES[key]
        values = {}
        if scan and show:
            values = {
                "carrier": tracker.carrier,
                "date": scan.datetime.strftime("%d %b %Y"),
                "deadline": due.strftime("%d %b, %H:%M UTC") if due else "",
            }
        return {
            "code": key,
            "title": title,
            "action": action,
            "reason": why,
            "draft": draft.format(**values),
            "due": due.isoformat() if due else None,
            "ai": ai,
            "refs": refs.copy(),
            "show": show,
            "trace": key in ("trace", "delay"),
        }

    if not ticket.verified or (
        order and order.customer_id != ticket.ticket.customer.id
    ):
        return result(
            "verify",
            "The customer and the order owner must match before sharing shipment details.",
            False,
        )
    if not order:
        return result("missing", "No order snapshot is available.", False)
    refs.append(f"Order {order.name}")
    if order.fulfillment_count != 1:
        return result(
            "specialist", "Multiple parcels require item-level matching.", False
        )
    if order.refunded or order.replacement_order:
        return result("prior", "The store already recorded a refund or replacement.")
    if not tracker or tracker.tracking_code != order.tracking_code:
        return result(
            "missing",
            "No carrier record matches both the tracker ID and tracking number.",
            False,
        )
    refs.append(f"{tracker.carrier} · {tracker.tracking_code}")
    if ai["label"] != "missing":
        return result(
            "specialist",
            "The message may concern another issue. Review its intent before using the shipment workflow.",
        )
    if order.value_cents >= 30000:
        return result(
            "high", "A lead must review orders worth 300 or more in the order currency."
        )
    if (
        tracker.status != scan.status
        or any(s.status == "delivered" for s in tracker.tracking_details[:-1])
        and scan.status != "delivered"
    ):
        return result(
            "specialist", "The carrier summary conflicts with the scan history."
        )
    if tracker.status == "delivered":
        boundary = scan.datetime + timedelta(hours=24)
        if now < boundary:
            due = boundary
            return result("wait", "The 24-hour delivery grace period is still open.")
        return result(
            "trace",
            "The customer disputes delivery and the 24-hour grace period has passed. A delivery scan cannot establish receipt.",
        )
    if tracker.status in ("in_transit", "out_for_delivery", "pre_transit"):
        boundary = scan.datetime + timedelta(hours=72)
        if now < boundary:
            due = boundary
            return result(
                "moving", "The latest scan is within the 72-hour monitoring window."
            )
        return result("delay", "No new tracking scan in at least 72 hours.")
    if tracker.status in ("failure", "return_to_sender"):
        return result("exception", "The carrier could not complete delivery.")
    return result("specialist", "This carrier status needs an agent’s interpretation.")
