"""Browse both apps locally, building any company's grid the first time it is opened.

    python3 -m enduring.serve            then open http://localhost:8765/company/

Serves site/ like `python3 -m http.server`, except that a request for a company grid
that has not been built yet fetches that company's filings from NSE (20-60 seconds)
and builds it, and /company/live/SYMBOL.json relays NSE's intraday chart for the
latest session (the price chart's 1D view; a static host has no 1D view).
Needs the weekly price store, so run `python3 -m enduring.update` once first.
Listens on 127.0.0.1 only.
"""
import argparse
import http.server
import json
import re
import sys
import threading
import time
import urllib.parse
from functools import partial

from . import build, config, sources, store, update

PREFIX = "/company/data/c/"
LIVE_PREFIX = "/company/live/"
LIVE_TTL = 60          # seconds an intraday answer is reused
_live_cache = {}
_live_lock = threading.Lock()
_live_session = None
SYMBOL = re.compile(r"^[A-Z0-9&\-]{1,20}$")
_build_lock = threading.Lock()


class BuildError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def ensure_built(symbol):
    """Build one company's grid if it is missing. Raises BuildError."""
    if not SYMBOL.match(symbol):
        raise BuildError(404, "not an NSE symbol")
    with _build_lock:  # one build at a time: they share the state file and NSE session
        if (config.COMPANY_OUT / (symbol + ".json")).exists():
            return
        known = {r["symbol"] for r in store.read_equities()}
        if symbol not in known:
            raise BuildError(404, "%s is not in NSE's list of listed equities" % symbol)
        if not store.price_dates():
            raise BuildError(503, "no price history yet: run python3 -m enduring.update once first")
        today = build.today_ist()
        state = store.load_state()
        try:
            update.update_company(symbol, state, today, update.Sessions())
        except build.NoData as e:
            raise BuildError(404, str(e))
        except Exception as e:  # NSE refused or timed out
            raise BuildError(502, "could not fetch filings from NSE: %s" % e)
        finally:
            store.save_state(state)
        ctx = build.Context(today, state=state)
        try:
            build.write_company(symbol, ctx)
        except build.NoData as e:
            raise BuildError(404, str(e))
        build.write_index(ctx)


def intraday(symbol):
    """The latest session's intraday prices from NSE, as NSE's own quote page draws them.

    Returns {"prev": previous close, "points": [[ms, price], ...]} with times in IST
    written as if UTC (NSE's convention), normal-market points only. Raises BuildError.
    """
    global _live_session
    if not SYMBOL.match(symbol):
        raise BuildError(404, "not an NSE symbol")
    with _live_lock:
        hit = _live_cache.get(symbol)
        if hit and time.time() - hit[0] < LIVE_TTL:
            return hit[1]
        if _live_session is None:
            _live_session = sources.Session(config.URL_RESULTS_PAGE)
        data = None
        try:
            for series in ("EQN", "BEN", "BZN"):
                data = _live_session.json(config.URL_INTRADAY.format(ident=urllib.parse.quote(symbol + series)))
                if data and data.get("grapthData"):
                    break
        except Exception as e:
            raise BuildError(502, "NSE intraday chart unavailable: %s" % e)
        points = [[p[0], p[1]] for p in (data or {}).get("grapthData") or []
                  if len(p) >= 3 and p[2] == "NM" and p[1]]
        if not points:
            raise BuildError(404, "no intraday prices from NSE for %s" % symbol)
        body = {"symbol": symbol, "prev": (data or {}).get("closePrice"), "points": points,
                "fetched": int(time.time())}
        _live_cache[symbol] = (time.time(), body)
        return body


class Handler(http.server.SimpleHTTPRequestHandler):
    def _send(self, status, body, content_type):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith(LIVE_PREFIX) and path.endswith(".json"):
            symbol = urllib.parse.unquote(path[len(LIVE_PREFIX):-len(".json")]).upper()
            try:
                self._send(200, json.dumps(intraday(symbol), separators=(",", ":")), "application/json")
            except BuildError as e:
                self._send(e.status, str(e), "text/plain; charset=utf-8")
            return
        if path.startswith(PREFIX) and path.endswith(".json"):
            symbol = urllib.parse.unquote(path[len(PREFIX):-len(".json")]).upper()
            try:
                ensure_built(symbol)
            except BuildError as e:
                self._send(e.status, str(e), "text/plain; charset=utf-8")
                return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    handler = partial(Handler, directory=str(config.ROOT / "site"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print("Serving http://localhost:%d/company/  (Ctrl+C to stop)" % args.port, file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
