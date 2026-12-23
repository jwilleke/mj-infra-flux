#!/usr/bin/env python3
"""GrandpaOfFuture (Limits Off) social-metrics exporter (mj-infra-flux#357).

Polls the Postiz Public API for the YouTube channel analytics and per-post
metrics of the GrandpaOfFuture channels and serves them as Prometheus metrics
on /metrics. Standard library only (runs on python:3.13-alpine, script mounted
read-only from a ConfigMap, like briefing-status).

The Postiz API key is read from POSTIZ_API_KEY and is never logged.
"""
import datetime
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_URL = os.environ.get("POSTIZ_BASE_URL", "https://postiz.nerdsbythehour.com/api/public/v1").rstrip("/")
API_KEY = os.environ.get("POSTIZ_API_KEY", "")
YOUTUBE_INTEGRATION_ID = os.environ.get("YOUTUBE_INTEGRATION_ID", "cmxvrwc640001ni7m6m82vgyy")
X_INTEGRATION_ID = os.environ.get("X_INTEGRATION_ID", "cmxvsl15m0001ky7szsdc9ymz")
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "900"))
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "9108"))
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "30"))
# Posts older than the analytics window still get live per-post snapshots.
POSTS_LOOKBACK_DAYS = int(os.environ.get("POSTS_LOOKBACK_DAYS", "90"))
HTTP_TIMEOUT = int(os.environ.get("HTTP_TIMEOUT_SECONDS", "30"))
TITLE_MAX = 60

PLATFORMS = {"youtube": YOUTUBE_INTEGRATION_ID, "x": X_INTEGRATION_ID}
INTEGRATION_PLATFORM = {v: k for k, v in PLATFORMS.items() if v}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("gof-exporter")


class ApiError(Exception):
    pass


def api_get(path, params=None):
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": API_KEY,
            "Accept": "application/json",
            "User-Agent": "grandpaoffuture-social-exporter",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        # Never include headers (they carry the key) in errors.
        raise ApiError(f"GET {path}: HTTP {e.code}") from None
    except (urllib.error.URLError, OSError) as e:
        raise ApiError(f"GET {path}: {type(e).__name__}: {getattr(e, 'reason', e)}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise ApiError(f"GET {path}: response is not JSON") from None


def to_float(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def slug(label):
    s = re.sub(r"[^a-z0-9]+", "_", str(label or "").lower()).strip("_")
    return s or "unknown"


def clean_text(s, limit=TITLE_MAX):
    s = "".join(ch for ch in str(s or "") if ch.isprintable())
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def parse_date(d):
    try:
        return datetime.datetime.strptime(str(d)[:10], "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def post_title(post):
    settings = post.get("settings")
    if isinstance(settings, str):
        try:
            settings = json.loads(settings)
        except ValueError:
            settings = None
    if isinstance(settings, dict) and settings.get("title"):
        return clean_text(settings["title"])
    content = post.get("content") or ""
    first = str(content).strip().splitlines()[0] if str(content).strip() else ""
    return clean_text(first) or clean_text(post.get("id"))


def esc_label(v):
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def fmt_value(v):
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return repr(v) if isinstance(v, float) else str(v)


class Metrics:
    """Ordered families: name -> (type, help, list of (labels dict, value))."""

    def __init__(self):
        self.families = {}

    def add(self, name, mtype, help_, labels, value):
        fam = self.families.setdefault(name, [mtype, help_, []])
        fam[2].append((labels, value))

    def render(self):
        out = []
        for name, (mtype, help_, samples) in self.families.items():
            out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} {mtype}")
            for labels, value in samples:
                if labels:
                    ls = ",".join(f'{k}="{esc_label(v)}"' for k, v in labels.items())
                    out.append(f"{name}{{{ls}}} {fmt_value(value)}")
                else:
                    out.append(f"{name} {fmt_value(value)}")
        return "\n".join(out) + "\n"


def collect(now=None):
    """Run one poll. Returns (metrics_text, ok, errors)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    m = Metrics()
    errors = 0

    # YouTube channel analytics (YouTube Analytics API lags ~2-3 days).
    try:
        series = api_get(f"/analytics/{urllib.parse.quote(YOUTUBE_INTEGRATION_ID)}", {"date": LOOKBACK_DAYS})
        if not isinstance(series, list):
            raise ApiError("channel analytics: unexpected response shape")
        for s in series:
            if not isinstance(s, dict):
                continue
            metric = slug(s.get("label"))
            total = to_float(s.get("total"))
            if total is not None:
                m.add("gof_youtube_channel_total", "gauge",
                      "YouTube channel analytics total over the lookback window (Postiz).",
                      {"metric": metric, "window_days": str(LOOKBACK_DAYS)}, total)
            latest = None
            for pt in s.get("data") or []:
                if isinstance(pt, dict) and to_float(pt.get("total")) is not None:
                    latest = pt
            if latest is not None:
                m.add("gof_youtube_channel_latest", "gauge",
                      "Latest non-null daily value in the YouTube channel analytics series.",
                      {"metric": metric}, to_float(latest.get("total")))
                ts = parse_date(latest.get("date"))
                if ts is not None:
                    m.add("gof_youtube_channel_latest_date_timestamp_seconds", "gauge",
                          "Date (UTC midnight) of the latest YouTube channel analytics point; shows the YouTube reporting lag.",
                          {"metric": metric}, ts)
    except ApiError as e:
        errors += 1
        log.warning("channel analytics failed: %s", e)

    # Published posts per platform.
    start = (now - datetime.timedelta(days=POSTS_LOOKBACK_DAYS)).isoformat().replace("+00:00", "Z")
    end = (now + datetime.timedelta(days=1)).isoformat().replace("+00:00", "Z")
    posts = []
    try:
        resp = api_get("/posts", {"startDate": start, "endDate": end})
        posts = resp.get("posts") if isinstance(resp, dict) else resp
        if not isinstance(posts, list):
            raise ApiError("posts: unexpected response shape")
    except ApiError as e:
        errors += 1
        posts = []
        log.warning("posts listing failed: %s", e)

    seen = {p: 0 for p in PLATFORMS}
    for post in posts:
        if not isinstance(post, dict) or post.get("state") != "PUBLISHED":
            continue
        integ = post.get("integration") or {}
        platform = INTEGRATION_PLATFORM.get(integ.get("id")) or integ.get("providerIdentifier")
        if platform not in PLATFORMS:
            continue
        seen[platform] += 1
        pid = str(post.get("id") or "")
        if not pid:
            continue
        try:
            stats = api_get(f"/analytics/post/{urllib.parse.quote(pid)}", {"date": LOOKBACK_DAYS})
        except ApiError as e:
            errors += 1
            log.warning("post analytics failed for %s: %s", pid, e)
            continue
        if not isinstance(stats, list):
            errors += 1
            log.warning("post analytics for %s: unexpected response shape", pid)
            continue
        # [] is normal for X while DISABLE_X_ANALYTICS=true.
        labels_base = {
            "platform": platform,
            "post_id": pid,
            "release_id": clean_text(post.get("releaseId"), 40),
            "title": post_title(post),
        }
        for s in stats:
            if not isinstance(s, dict):
                continue
            val = to_float(s.get("total"))
            if val is None:
                pts = [p for p in (s.get("data") or []) if isinstance(p, dict) and to_float(p.get("total")) is not None]
                val = to_float(pts[-1]["total"]) if pts else None
            if val is None:
                continue
            labels = dict(labels_base)
            labels["metric"] = slug(s.get("label"))
            m.add("gof_post_metric", "gauge",
                  "Latest per-post metric snapshot from Postiz (live).", labels, val)
    for platform, n in seen.items():
        m.add("gof_collector_posts_seen", "gauge",
              "Published posts found in Postiz for the platform in the posts lookback window.",
              {"platform": platform}, n)
    return m, errors


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.data_text = ""
        self.up = 0
        self.last_success = None
        self.errors_total = 0

    def poll_once(self):
        try:
            m, errors = collect()
        except Exception as e:  # keep serving the last good snapshot
            m, errors = Metrics(), 1
            log.error("poll crashed: %s: %s", type(e).__name__, e)
        ok = errors == 0
        with self.lock:
            self.errors_total += errors
            self.up = 1 if ok else 0
            if ok:
                self.last_success = time.time()
                self.data_text = m.render()
            # Failed or partial poll: keep the last good snapshot (posts_seen,
            # post_metric and channel series) instead of replacing it with the
            # zeros/gaps of the failed poll. Before the first success nothing
            # is published, so a failure never shows up as posts_seen 0.
            # gof_collector_up and gof_collector_errors_total above still
            # report the failure.
        log.info("poll finished: ok=%s errors=%d", ok, errors)

    def render(self):
        with self.lock:
            parts = [self.data_text.rstrip("\n")] if self.data_text else []
            tail = Metrics()
            tail.add("gof_collector_up", "gauge", "1 if the last Postiz poll fully succeeded, 0 otherwise.", {}, self.up)
            tail.add("gof_collector_errors_total", "counter", "Total Postiz API or collection errors since start.", {}, self.errors_total)
            if self.last_success is not None:
                tail.add("gof_collector_last_success_timestamp_seconds", "gauge",
                         "Unix time of the last fully successful Postiz poll.", {}, self.last_success)
            parts.append(tail.render().rstrip("\n"))
            return "\n".join(p for p in parts if p) + "\n"


STATE = State()


def poll_loop():
    while True:
        STATE.poll_once()
        time.sleep(POLL_INTERVAL_SECONDS)


class Handler(BaseHTTPRequestHandler):
    server_version = "gof-exporter"

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/metrics":
            body = STATE.render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        elif path in ("/healthz", "/"):
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
        else:
            body = b"not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # quiet access log
        pass


def main():
    if not API_KEY:
        log.warning("POSTIZ_API_KEY is not set; Postiz requests will fail")
    threading.Thread(target=poll_loop, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    log.info("listening on :%d", LISTEN_PORT)
    srv.serve_forever()


if __name__ == "__main__":
    main()
