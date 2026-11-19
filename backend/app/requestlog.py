"""One structured log line per request, and the app's own log lines on stdout.

On GKE everything a container writes to stdout lands in Cloud Logging, and a
line that is a JSON object becomes a structured entry: `severity` sets the
level, `message` is the summary line, `httpRequest` is shown as a request, and
every other key is filterable as jsonPayload.<key> (docs/monitoring.md has the
queries). The line for a request:

    {"severity": "INFO", "message": "GET /events/{event_id}/rsvp 200 12ms", "method": "GET",
     "route": "/events/{event_id}/rsvp", "status": 200, "latency_ms": 12.3,
     "httpRequest": {"requestMethod": "GET", "status": 200, "latency": "0.012s"}}

`route` is the matched route's template, never the raw path: no event or user
ids, no query string (where `/feed?q=` carries what someone searched for), no
headers (where the token is). A path no route matches is `<unmatched>`.
Successful /health checks are not logged: the cluster probes it every few
seconds. 5xx lines are ERROR, 4xx WARNING, the rest INFO. This replaces
uvicorn's access log, which printed full URLs with their query strings and is
turned off where uvicorn starts (`--no-access-log`).

`configure()` also gives the `yardbird` and `app` loggers a stdout handler:
uvicorn configures only its own loggers, so without one the backend's INFO lines
(`data versions:` at startup, the RAG and assistant logs) were dropped.
"""
import json
import logging
import sys
import time

from fastapi import FastAPI, Request

access_log = logging.getLogger("yardbird.access")

QUIET_ROUTES = {"/health"}


def configure() -> None:
    """A plain stdout handler on the app's logger trees, once. Leaves the root logger
    alone, so a CLI's own basicConfig and pytest's capture work as before."""
    for name in ("yardbird", "app"):
        logger = logging.getLogger(name)
        if not logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)


def entry(method: str, route: str, status: int, latency_s: float) -> dict:
    severity = "ERROR" if status >= 500 else "WARNING" if status >= 400 else "INFO"
    latency_ms = round(latency_s * 1000, 1)
    return {
        "severity": severity,
        "message": f"{method} {route} {status} {latency_ms:.0f}ms",
        "method": method,
        "route": route,
        "status": status,
        "latency_ms": latency_ms,
        "httpRequest": {"requestMethod": method, "status": status, "latency": f"{latency_s:.3f}s"},
    }


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def log_request(request: Request, call_next):
        start = time.perf_counter()
        status = 500  # if the handler raises, the client gets a 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", None) or "<unmatched>"
            if not (route in QUIET_ROUTES and status < 400):
                line = entry(request.method, route, status, time.perf_counter() - start)
                level = getattr(logging, line["severity"])
                access_log.log(level, json.dumps(line))
