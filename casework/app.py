import hmac
import json
import os
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .contracts import ADAPTERS
from .store import Conflict, approve, db, ingest, init, inspect, queue


@asynccontextmanager
async def startup(app):
    init()
    yield


def required(key):
    val = os.environ.get(key, "")
    if len(val) < 24:
        raise RuntimeError(f"Set {key} to at least 24 random characters")
    return val


app = FastAPI(
    title="Parcelcase",
    version="1.0",
    lifespan=startup,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    SessionMiddleware,
    secret_key=required("SESSION_KEY"),
    session_cookie="parcelcase",
    same_site="strict",
    max_age=14400,
    https_only=os.getenv("SECURE") == "1",
)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)
app.mount("/static", StaticFiles(directory="casework/static"), name="static")
templates = Jinja2Templates(directory="casework/templates")


def datefmt(x):
    if isinstance(x, str):
        x = datetime.fromisoformat(x)
    return x.strftime("%d %b · %H:%M")


templates.env.filters.update(datefmt=datefmt, decode=json.loads)
PASSWORD = required("AGENT_PASSWORD")
TOKEN = required("INGRESS_TOKEN")
attempts = deque(maxlen=20)


@app.middleware("http")
async def guard(request: Request, call_next):
    if (
        not request.headers.get("content-length", "0").isdigit()
        or int(request.headers.get("content-length", "0")) > 131072
    ):
        return JSONResponse({"error": "Request too large"}, 413)
    if request.method == "POST" and "content-length" not in request.headers:
        return JSONResponse({"error": "Length required"}, 411)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'; object-src 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
    )
    return response


@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT 1 FROM events LIMIT 1")
    return {"status": "ok"}


@app.get("/login")
def login(request: Request):
    request.session.setdefault("login", secrets.token_urlsafe(28))
    return templates.TemplateResponse(request=request, name="login.html")


def equal(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


@app.post("/login")
def signin(request: Request, password: str = Form(), nonce: str = Form()):
    if not equal(nonce, request.session.get("login", "")):
        raise HTTPException(403)
    if len(attempts) == 20 and time.monotonic() - attempts[0] < 300:
        raise HTTPException(429)
    if not equal(password, PASSWORD):
        attempts.append(time.monotonic())
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Please check your operator password."},
            status_code=401,
        )
    request.session.clear()
    request.session["csrf"] = secrets.token_urlsafe(28)
    return RedirectResponse("/", 303)


def check(request, nonce):
    if not nonce or not equal(nonce, request.session.get("csrf", "")):
        raise HTTPException(403)


@app.post("/logout")
def logout(request: Request, nonce: str = Form()):
    check(request, nonce)
    request.session.clear()
    return RedirectResponse("/login", 303)


@app.post("/ingress/{source}")
async def ingress(source: str, request: Request):
    if not equal(request.headers.get("authorization", ""), "Bearer " + TOKEN):
        raise HTTPException(401)
    if source not in ADAPTERS:
        raise HTTPException(404)
    try:
        data = await request.json()

        def receive():
            with db(True) as c:
                return ingest(c, source, data)

        return {"result": await run_in_threadpool(receive)}
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    except (ValidationError, ValueError):
        raise HTTPException(
            422, "Invalid projection. Check adapter fields and timestamps."
        ) from None


@app.get("/")
def dashboard(
    request: Request, ticket: int | None = None, q: str = "", view: str = "all"
):
    if not request.session.get("csrf"):
        return RedirectResponse("/login", 303)
    with db() as c:
        rows = queue(c)
        pending = sum(not r["prior"] for r in rows)
        selected = [
            r
            for r in rows
            if (view == "all" or (view == "prepared" if r["prior"] else view == "open"))
            and q.lower()
            in (
                r["id"]
                + " "
                + r["p"]["title"]
                + " "
                + (r["order"].name + " " + r["order"].item if r["order"] else "")
            ).lower()
        ]
        case = next(
            (r for r in selected if r["id"] == str(ticket)),
            selected[0] if selected else None,
        )
        history = (
            c.execute(
                "SELECT * FROM reviews WHERE ticket=? ORDER BY id DESC", (case["id"],)
            ).fetchall()
            if case
            else []
        )
    return templates.TemplateResponse(
        request=request,
        name="desk.html",
        context=dict(
            items=selected,
            total=len(rows),
            pending=pending,
            case=case,
            history=history,
            q=q,
            view=view,
            alert=request.session.pop("alert", ""),
        ),
    )


@app.post("/tickets/{ticket}/review")
def review(
    request: Request,
    ticket: int,
    nonce: str = Form(),
    revision: str = Form(),
    choice: str = Form(),
    reason: str = Form(),
):
    check(request, nonce)
    try:
        with db(True) as c:
            approve(c, ticket, revision, choice, reason)
    except Conflict as e:
        request.session["alert"] = str(e)
    except KeyError:
        raise HTTPException(404) from None
    return RedirectResponse("/?ticket=" + str(ticket), 303)


@app.get("/tickets/{ticket}/decision")
def decision(ticket: int, request: Request):
    if not request.session.get("csrf"):
        raise HTTPException(401)
    with db() as c:
        try:
            r = inspect(c, ticket)
        except KeyError:
            raise HTTPException(404) from None
    return {
        "ticket": r["id"],
        "revision": r["rev"],
        "prepared": bool(r["prior"]),
        "decision": r["p"],
    }


@app.get("/records/{record}")
def evidence(record: int, request: Request):
    if not request.session.get("csrf"):
        raise HTTPException(401)
    with db() as c:
        row = c.execute("SELECT * FROM reviews WHERE id=?", (record,)).fetchone()
    if not row:
        raise HTTPException(404)
    result = dict(row)
    for key in ["snapshot", "payload"]:
        result[key] = json.loads(result[key])
    for key in ["request_hash", "trace_key", "closed"]:
        result.pop(key)
    return JSONResponse(
        result,
        headers={"Content-Disposition": f"attachment; filename=decision-{record}.json"},
    )
