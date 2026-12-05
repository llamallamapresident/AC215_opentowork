"""Following a Cloudflare quick tunnel, whose https address is new every time it starts.

Meta calls the WhatsApp webhook only over https, and the free way to have https without a
domain is a quick tunnel (docs/notifications-setup.md). Its address changes whenever the
tunnel restarts, and Cloudflare drops quick tunnels when it likes, which meant registering
the webhook in Meta's dashboard again by hand. cloudflared says its current address on its
metrics server (`--metrics 0.0.0.0:2000`, GET /quicktunnel -> {"hostname": ...}), so the
backend follows it instead:

    TUNNEL_METRICS_URL     cloudflared's metrics server: http://tunnel:2000 under compose's
                           `tunnel` profile and on GKE (k8s/optional/tunnel.yaml, written by
                           `deploy-gke.sh tunnel`). Empty, the default, turns all of this off.
    TUNNEL_IS_PUBLIC_URL   true on GKE, where the tunnel fronts the whole app (website, API,
                           /email), so APP_URL and PUBLIC_API_URL follow it too. In compose it
                           fronts the backend alone, and the links stay on localhost.

The backend checks every WATCH_INTERVAL_S (`start_watch`, at startup): the public URL in this
process, and Meta's webhook through whatsapp.follow_webhook, which moves it only once the
address Meta has stops answering, so two machines sharing the test number never take it
from each other while both are up. The digest and the reminders read the address once as
they start (`refresh_public_url`).
"""
from __future__ import annotations

import logging
import os
import threading
import time

import httpx

from . import notify

log = logging.getLogger("yardbird.tunnel")

TUNNEL_METRICS_URL = os.environ.get("TUNNEL_METRICS_URL", "").strip().rstrip("/")
TUNNEL_IS_PUBLIC_URL = os.environ.get("TUNNEL_IS_PUBLIC_URL", "").strip().lower() in ("1", "true", "yes")
WATCH_INTERVAL_S = float(os.environ.get("TUNNEL_WATCH_INTERVAL_S", "60"))
RECHECK_META_S = 600           # an unchanged address that Meta already has is re-checked this often
UNREACHABLE_WARN_AFTER = 2     # checks in a row our own address must fail before saying so
TIMEOUT_S = 5.0


def current_address(client: httpx.Client) -> str | None:
    """The tunnel's https address now, or None: no tunnel configured, not up yet, or it has
    no address (cloudflared answers with an empty hostname until Cloudflare gives one)."""
    if not TUNNEL_METRICS_URL:
        return None
    try:
        response = client.get(f"{TUNNEL_METRICS_URL}/quicktunnel", timeout=TIMEOUT_S)
        hostname = str(response.json().get("hostname") or "").strip() if response.is_success else ""
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return f"https://{hostname}" if hostname else None


def use_public_url(address: str | None) -> None:
    """Point the links this process writes (emails, WhatsApp) at `address`, on GKE only."""
    if not (TUNNEL_IS_PUBLIC_URL and address) or notify.APP_URL == address:
        return
    log.info("public address is now %s", address)
    notify.APP_URL = notify.PUBLIC_API_URL = address


def refresh_public_url() -> None:
    """Once, for a job that sends links (the digest, the reminders)."""
    if TUNNEL_METRICS_URL and TUNNEL_IS_PUBLIC_URL:
        with httpx.Client() as client:
            use_public_url(current_address(client))


class Watch:
    """One check after another: the tunnel's address, then Meta's webhook when WhatsApp is set up."""

    def __init__(self):
        self.settled: tuple[str, float] | None = None   # (the address Meta was seen to have, when)
        self.misses: dict[str, int] = {}                # checks in a row our own address did not answer

    def check(self, client: httpx.Client, now: float | None = None) -> str | None:
        from . import whatsapp  # late: whatsapp imports most of the app
        now = time.monotonic() if now is None else now
        address = current_address(client)
        if address is None:
            return None
        use_public_url(address)
        if not whatsapp.configured():
            return None
        if not whatsapp.answers(client, address):
            # A new address takes a minute to resolve everywhere. Past that: cloudflared keeps
            # running when Cloudflare drops its tunnel ("Tunnel not found"), with an address
            # that no longer leads here. On GKE its liveness probe restarts it; in compose,
            # `docker compose --profile tunnel restart tunnel`.
            self.misses[address] = self.misses.get(address, 0) + 1
            if self.misses[address] == UNREACHABLE_WARN_AFTER:
                log.warning("the tunnel's address %s does not reach this backend; restart the tunnel", address)
            return "unreachable"
        self.misses.pop(address, None)
        if self.settled and self.settled[0] == address and now - self.settled[1] < RECHECK_META_S:
            return "ok"
        try:
            outcome = whatsapp.follow_webhook(address)
        except whatsapp.WhatsAppError as exc:
            # Usually Meta's handshake could not reach the new address yet: a new hostname
            # takes a minute to resolve everywhere. The next check tries again.
            log.warning("whatsapp webhook not moved to %s yet: %s (code %s)", address, exc.kind, exc.code)
            return "failed"
        self.settled = (address, now) if outcome == "ok" or outcome == "moved" else None
        return outcome


def start_watch() -> threading.Event | None:
    """Start the checks in a background thread; set the returned event to stop them. None
    (nothing started) without TUNNEL_METRICS_URL, or with nothing to follow: neither the
    public URL (TUNNEL_IS_PUBLIC_URL) nor WhatsApp."""
    from . import whatsapp
    if not TUNNEL_METRICS_URL or not (TUNNEL_IS_PUBLIC_URL or whatsapp.configured()):
        return None
    stop = threading.Event()
    watch = Watch()

    def loop() -> None:
        with httpx.Client() as client:
            while True:
                try:
                    watch.check(client)
                except Exception:
                    log.exception("tunnel check failed")
                if stop.wait(WATCH_INTERVAL_S):
                    return

    threading.Thread(target=loop, name="tunnel-watch", daemon=True).start()
    log.info("following the tunnel at %s every %ss", TUNNEL_METRICS_URL, int(WATCH_INTERVAL_S))
    return stop
