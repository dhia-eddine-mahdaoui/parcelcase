"""Fictional storefront, helpdesk and carrier projections."""

from datetime import timedelta

from .store import clock, db, ingest, init

ROWS = [
    (
        "Tracking says delivered but I can’t find the parcel. I checked with my neighbours and there’s nothing at my door.",
        "delivered",
        37,
        "Waxed canvas tote",
        8900,
        "Front door delivery recorded",
    ),
    (
        "Where is my order? No updates for days.",
        "in_transit",
        98,
        "Merino travel wrap",
        12900,
        "Departed the sorting facility",
    ),
    (
        "Tracking says delivered but it is not here.",
        "delivered",
        6,
        "Cedar candle set",
        5200,
        "Delivered to mail room",
    ),
    (
        "My package was delivered to the wrong house.",
        "delivered",
        29,
        "Weekender bag",
        36800,
        "Delivery recorded",
    ),
    (
        "I didn’t receive my delivery.",
        "failure",
        5,
        "Field notebook",
        2200,
        "Access unavailable",
    ),
    (
        "Tracking hasn’t moved in a week. Is my parcel lost?",
        "in_transit",
        92,
        "Rain shell",
        14500,
        "Processed at depot",
    ),
    (
        "The item was broken when I opened it.",
        "delivered",
        31,
        "Stoneware mug",
        3400,
        "Delivery recorded",
    ),
    (
        "My parcel says delivered but it is not here.",
        "delivered",
        48,
        "Canvas cap",
        4600,
        "Delivered to reception",
    ),
]


def sample(i, now=None):
    body, status, hours, item, value, note = ROWS[i]
    at = now or clock()
    scan = at - timedelta(hours=hours)
    id = 8412 + i
    common = {"id": f"trk_{id}", "tracking_code": f"CP{76230148 + i}CA"}
    return {
        "gorgias": {
            "ticket": {"id": 4821 + i, "customer": {"id": 180 + i}},
            "message": {
                "id": 56129 + i,
                "body_text": body,
                "from_agent": False,
                "created_datetime": (at - timedelta(minutes=10 + i * 11)).isoformat(),
            },
            "verified": i != 5,
            "order_id": str(id),
        },
        "order": {
            "id": str(id),
            "name": f"#{id}",
            "customer_id": 180 + i,
            "tracker_id": common["id"],
            "tracking_code": common["tracking_code"],
            "updated_at": (scan - timedelta(hours=55)).isoformat(),
            "item": item,
            "value_cents": value,
            "currency": "CAD",
            "refunded": i == 7,
        },
        "easypost": {
            "id": f"evt_{id}",
            "description": "tracker.updated",
            "result": {
                **common,
                "object": "Tracker",
                "carrier": "Canada Post",
                "updated_at": scan.isoformat(),
                "status": status,
                "tracking_details": [
                    {
                        "datetime": (scan - timedelta(hours=46)).isoformat(),
                        "status": "pre_transit",
                        "message": "Shipping label created",
                    },
                    {
                        "datetime": (scan - timedelta(hours=28)).isoformat(),
                        "status": "in_transit",
                        "message": "Accepted at origin facility",
                    },
                    {
                        "datetime": (scan - timedelta(hours=9)).isoformat(),
                        "status": "in_transit",
                        "message": "Processed at regional hub",
                    },
                    {"datetime": scan.isoformat(), "status": status, "message": note},
                ],
            },
        },
    }


def seed():
    init()
    with db(True) as c:
        if c.execute("SELECT 1 FROM events LIMIT 1").fetchone():
            return
        now = clock()
        for i in range(len(ROWS)):
            for source, data in sample(i, now).items():
                ingest(c, source, data)


if __name__ == "__main__":
    seed()
