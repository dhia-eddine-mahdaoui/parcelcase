import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .contracts import ADAPTERS
from .policy import decide


class Conflict(ValueError):
    pass


def clock():
    return datetime.now(timezone.utc).replace(microsecond=0)


def pack(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(pack(obj).encode()).hexdigest()


@contextmanager
def db(write=False):
    path = Path(os.getenv("DB", "state/parcel.sqlite"))
    path.parent.mkdir(exist_ok=True, parents=True)
    conn = sqlite3.connect(path, timeout=4, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init():
    with db(True) as c:
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS events (
          source TEXT, event_id TEXT, ref TEXT, at TEXT, arrived TEXT, payload TEXT,
          PRIMARY KEY(source,event_id), UNIQUE(source,ref,at));
        CREATE INDEX IF NOT EXISTS latest ON events(source,ref,at DESC);
        CREATE TABLE IF NOT EXISTS reviews (
          id INTEGER PRIMARY KEY, ticket TEXT, revision TEXT UNIQUE, actor TEXT,
          choice TEXT, reason TEXT, created TEXT, snapshot TEXT, payload TEXT,
          trace_key TEXT UNIQUE, request_hash TEXT, closed TEXT);
        CREATE INDEX IF NOT EXISTS history ON reviews(ticket,id DESC);
        """)


def ingest(c, source, data):
    obj = ADAPTERS[source].model_validate(data)
    if source == "gorgias":
        event, ref, stamp = obj.message.id, obj.ticket.id, obj.message.created_datetime
    elif source == "order":
        event, ref, stamp = (
            f"{obj.id}:{obj.updated_at.astimezone(timezone.utc).isoformat()}",
            obj.id,
            obj.updated_at,
        )
    else:
        event, ref, stamp = obj.id, obj.result.id, obj.result.updated_at
    now = clock()
    if stamp > now:
        raise Conflict("Future update rejected.")
    key = str(ref)
    if source == "gorgias":
        prior = latest(c, source, key)
        if prior and prior.ticket.customer.id != obj.ticket.customer.id:
            raise Conflict("Ticket ownership changed.")
    for row in (
        [obj.message]
        if source == "gorgias"
        else [obj]
        if source == "order"
        else [obj.result, *obj.result.tracking_details]
    ):
        keyfield = (
            "created_datetime"
            if source == "gorgias"
            else "updated_at"
            if hasattr(row, "updated_at")
            else "datetime"
        )
        setattr(row, keyfield, getattr(row, keyfield).astimezone(timezone.utc))
    payload = pack(obj.model_dump(mode="json"))
    existing = c.execute(
        "SELECT payload FROM events WHERE source=? AND event_id=?", (source, str(event))
    ).fetchone()
    if existing:
        if existing[0] != payload:
            raise Conflict("Event identifier reused with different content.")
        return "duplicate"
    try:
        c.execute(
            "INSERT INTO events VALUES(?,?,?,?,?,?)",
            (
                source,
                str(event),
                key,
                stamp.astimezone(timezone.utc).isoformat(),
                now.isoformat(),
                payload,
            ),
        )
    except sqlite3.IntegrityError:
        raise Conflict("Two updates share a source timestamp.") from None
    return "accepted"


def latest(c, source, ref):
    row = c.execute(
        "SELECT payload FROM events WHERE source=? AND ref=? ORDER BY at DESC LIMIT 1",
        (source, str(ref)),
    ).fetchone()
    return ADAPTERS[source].model_validate_json(row[0]) if row else None


def inspect(c, id, at=None):
    ticket = latest(c, "gorgias", id)
    if not ticket:
        raise KeyError
    o = latest(c, "order", ticket.order_id)
    e = latest(c, "easypost", o.tracker_id) if o else None
    tracker = e.result if e and e.result.tracking_code == o.tracking_code else None
    p = decide(ticket, o, tracker, at or clock())
    trace_key = digest([ticket.order_id, o.tracker_id]) if p["trace"] else None
    rev = digest(
        [x.model_dump(mode="json") if x else None for x in (ticket, o, e)]
        + [p, "policy-1"]
    )
    prior = c.execute("SELECT * FROM reviews WHERE revision=?", (rev,)).fetchone()
    duplicate = (
        trace_key
        and c.execute(
            "SELECT id FROM reviews WHERE trace_key=? AND revision!=?", (trace_key, rev)
        ).fetchone()
    )
    if duplicate:
        p.update(
            title="Trace already prepared",
            action="Review existing trace",
            code="prior",
            reason="A trace exists for this shipment. Check the previous decision before preparing another.",
            trace=False,
        )
        trace_key = None
        rev = digest([rev, duplicate[0]])
        prior = c.execute("SELECT * FROM reviews WHERE revision=?", (rev,)).fetchone()
    can_see = ticket.verified and o and o.customer_id == ticket.ticket.customer.id
    return dict(
        id=str(id),
        ticket=ticket,
        order=o if can_see else None,
        tracker=tracker if can_see and p["show"] else None,
        p=p,
        rev=rev,
        trace_key=trace_key,
        prior=prior,
    )


def queue(c):
    return [
        inspect(c, row[0])
        for row in c.execute(
            "SELECT ref FROM events WHERE source='gorgias' GROUP BY ref ORDER BY MAX(at) DESC,ref"
        )
    ]


def approve(c, id, rev, choice, reason):
    if (
        choice not in ("prepare", "escalate")
        or len(reason.strip()) < 5
        or len(reason) > 500
    ):
        raise Conflict(
            "Choose a valid action and explain your decision in 5–500 characters."
        )
    signature = digest([str(id), rev, choice, reason])
    prior = c.execute(
        "SELECT id,request_hash FROM reviews WHERE revision=?", (rev,)
    ).fetchone()
    if prior:
        if prior[1] != signature:
            raise Conflict("This review already has a different decision.")
        return prior[0]
    case = inspect(c, id)
    if rev != case["rev"]:
        raise Conflict(
            "Shipment evidence changed. Reload and review the latest recommendation."
        )
    p = case["p"]
    action = p["action"] if choice == "prepare" else "Route to team lead"
    snapshot = {
        "policy": p,
        "revision": rev,
        "message_id": case["ticket"].message.id,
        "sources": [
            s.model_dump(mode="json") for s in [case["order"], case["tracker"]] if s
        ],
    }
    payload = {
        "internal_note": {
            "channel": "internal-note",
            "via": "api",
            "sender": {"email": "operator@example.invalid"},
            "from_agent": True,
            "body_text": f"{action}. {p['reason']} Evidence: {' / '.join(p['refs'])}.",
        },
        "ticket_id": int(id),
        "task": action,
        "due": p["due"],
        "reply_for_review": p["draft"] if choice == "prepare" else None,
        "simulation": True,
    }
    cur = c.execute(
        "INSERT INTO reviews(ticket,revision,actor,choice,reason,created,snapshot,payload,trace_key,request_hash) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            str(id),
            rev,
            "operator",
            choice,
            reason.strip(),
            clock().isoformat(),
            pack(snapshot),
            pack(payload),
            case["trace_key"] if choice == "prepare" else None,
            signature,
        ),
    )
    return cur.lastrowid
