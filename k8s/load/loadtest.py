#!/usr/bin/env python3
"""Load for the scaling demonstration: many concurrent readers of the deployed app.

    python3 k8s/load/loadtest.py --url https://yardbird.example.com --concurrency 20 --duration 120

Each worker thread loops GET requests over --path (default: the ranked feed, the tag
counts and /health) as fast as the app answers, and every --every seconds a line
reports the requests per second, the median and 95th-percentile latency and the
errors in that window. --json-out writes the whole run's summary as well.

Read-only by design, because it runs against the real deployment: only GET requests,
and no account is ever created (the app must not fill with test users). The feed
needs a signed-in user, so it signs in as an existing one: YARDBIRD_TOKEN (a token
copied from the browser's localStorage `yardbird.token`), or YARDBIRD_EMAIL with
YARDBIRD_PASSWORD (POST /auth/login once, before the load starts). Without either,
only /health (which checks the database too) is requested.

Standard library only, so it runs anywhere Python 3.10+ does, with nothing to install.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request

DEFAULT_PATHS = ("/feed", "/tags", "/health")
PUBLIC_PATHS = ("/health",)  # every other route needs a signed-in user
TIMEOUT_S = 30


def login(base: str, email: str, password: str) -> str:
    body = json.dumps({"email": email, "password": password}).encode()
    request = urllib.request.Request(f"{base}/auth/login", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        return json.loads(response.read())["token"]


class Window:
    """Latencies and errors since the last report, and over the whole run."""

    def __init__(self):
        self.lock = threading.Lock()
        self.latencies: list[float] = []
        self.errors = 0
        self.statuses: dict[str, int] = {}
        self.all_latencies: list[float] = []
        self.all_errors = 0

    def add(self, latency_ms: float | None, status: str) -> None:
        with self.lock:
            self.statuses[status] = self.statuses.get(status, 0) + 1
            if latency_ms is None:
                self.errors += 1
                self.all_errors += 1
            else:
                self.latencies.append(latency_ms)
                self.all_latencies.append(latency_ms)

    def take(self) -> tuple[list[float], int]:
        with self.lock:
            latencies, errors = self.latencies, self.errors
            self.latencies, self.errors = [], 0
            return latencies, errors


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1))))]


def worker(base: str, paths: list[str], token: str | None, stop: threading.Event, window: Window, offset: int):
    i = offset
    while not stop.is_set():
        path = paths[i % len(paths)]
        i += 1
        headers = {"Accept-Encoding": "gzip"}  # what a browser sends; the feed is gzip'd
        if token and path not in PUBLIC_PATHS:
            headers["Authorization"] = f"Bearer {token}"
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{base}{path}", headers=headers),
                                        timeout=TIMEOUT_S) as response:
                response.read()
                window.add((time.perf_counter() - started) * 1000, str(response.status))
        except urllib.error.HTTPError as exc:
            window.add(None, str(exc.code))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            window.add(None, type(exc).__name__)


def fmt(ms: float | None) -> str:
    return "-" if ms is None else f"{ms:,.0f} ms"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="the app's public address, e.g. https://yardbird.example.com")
    parser.add_argument("--path", action="append", help="a path to GET (repeatable); default /feed, /tags, /health")
    parser.add_argument("--concurrency", type=int, default=10, help="worker threads, each one request at a time")
    parser.add_argument("--duration", type=float, default=60, help="seconds of load")
    parser.add_argument("--every", type=float, default=10, help="seconds between progress lines")
    parser.add_argument("--json-out", help="write the run's summary here")
    args = parser.parse_args(argv)

    base = args.url.rstrip("/")
    token = os.environ.get("YARDBIRD_TOKEN") or None
    if not token and os.environ.get("YARDBIRD_EMAIL") and os.environ.get("YARDBIRD_PASSWORD"):
        token = login(base, os.environ["YARDBIRD_EMAIL"], os.environ["YARDBIRD_PASSWORD"])
    paths = list(args.path or DEFAULT_PATHS)
    if not token:
        skipped = [p for p in paths if p not in PUBLIC_PATHS]
        paths = [p for p in paths if p in PUBLIC_PATHS]
        if skipped:
            print(f"no YARDBIRD_TOKEN or YARDBIRD_EMAIL/PASSWORD: skipping {', '.join(skipped)}", file=sys.stderr)
        if not paths:
            print("nothing left to request", file=sys.stderr)
            return 2

    print(f"{time.strftime('%H:%M:%S')} load: {args.concurrency} workers for {args.duration:.0f} s "
          f"on {base} ({', '.join(paths)})", flush=True)
    window, stop = Window(), threading.Event()
    threads = [threading.Thread(target=worker, args=(base, paths, token, stop, window, n), daemon=True)
               for n in range(args.concurrency)]
    started = time.monotonic()
    for t in threads:
        t.start()
    lines = []
    try:
        while (elapsed := time.monotonic() - started) < args.duration:
            time.sleep(min(args.every, args.duration - elapsed))
            latencies, errors = window.take()
            span = args.every
            line = {"at": time.strftime("%H:%M:%S"), "rps": round(len(latencies) / span, 1),
                    "p50_ms": percentile(latencies, 50), "p95_ms": percentile(latencies, 95), "errors": errors}
            lines.append(line)
            print(f"{line['at']}  {line['rps']:6.1f} req/s   p50 {fmt(line['p50_ms']):>9}   "
                  f"p95 {fmt(line['p95_ms']):>9}   errors {errors}", flush=True)
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in threads:
        t.join(timeout=TIMEOUT_S)

    total = time.monotonic() - started
    all_lat = window.all_latencies
    summary = {"url": base, "paths": paths, "concurrency": args.concurrency, "seconds": round(total, 1),
               "requests": len(all_lat) + window.all_errors, "ok": len(all_lat), "errors": window.all_errors,
               "rps": round(len(all_lat) / total, 1) if total else 0.0,
               "p50_ms": percentile(all_lat, 50), "p95_ms": percentile(all_lat, 95),
               "mean_ms": round(statistics.fmean(all_lat), 1) if all_lat else None,
               "statuses": window.statuses, "windows": lines}
    print(f"{time.strftime('%H:%M:%S')} done: {summary['ok']} ok, {summary['errors']} errors, "
          f"{summary['rps']} req/s, p50 {fmt(summary['p50_ms'])}, p95 {fmt(summary['p95_ms'])}", flush=True)
    if args.json_out:
        with open(args.json_out, "w") as out:
            json.dump(summary, out, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
