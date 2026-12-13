"""Pure calculations on price series. No I/O, so these are easy to test."""
from bisect import bisect_right
from datetime import date, timedelta

PERIODS = {"1W": 7, "1M": 30, "3M": 91, "6M": 182, "1Y": 365, "3Y": 365 * 3, "5Y": 365 * 5}


def sma(values, n):
    """Trailing simple moving average; None until n points exist."""
    out, total = [None] * len(values), 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def rsi(values, n=14):
    """Wilder's RSI of the last point, or None if the series is too short."""
    if len(values) <= n:
        return None
    gain = loss = 0.0
    for i in range(1, n + 1):
        ch = values[i] - values[i - 1]
        gain += max(ch, 0.0)
        loss += max(-ch, 0.0)
    gain, loss = gain / n, loss / n
    for i in range(n + 1, len(values)):
        ch = values[i] - values[i - 1]
        gain = (gain * (n - 1) + max(ch, 0.0)) / n
        loss = (loss * (n - 1) + max(-ch, 0.0)) / n
    if loss == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + gain / loss)


def returns(dates, values):
    """Percent change over each period, measured back from the last point.

    Lookbacks are calendar based: "1M" compares with the last close on or before
    the same day a month earlier. A period longer than the history gives None.
    """
    out = {}
    if len(values) < 2:
        return out
    last_day, last = date.fromisoformat(dates[-1]), values[-1]
    out["1D"] = (last / values[-2] - 1) * 100
    targets = dict((k, last_day - timedelta(days=v)) for k, v in PERIODS.items())
    targets["YTD"] = date(last_day.year - 1, 12, 31)
    for label, target in targets.items():
        i = bisect_right(dates, target.isoformat()) - 1
        # No close on or before the target means the history is too short. A close
        # far before it (a long gap in the data) would also misstate the period.
        if i < 0 or (target - date.fromisoformat(dates[i])).days > 10:
            out[label] = None
        else:
            out[label] = (last / values[i] - 1) * 100
    return out


def percentile_rank(history, current):
    """Share of history at or below the current value, 0 to 100."""
    if not history:
        return None
    return 100.0 * sum(1 for v in history if v <= current) / len(history)


def quantile(sorted_values, q):
    if not sorted_values:
        return None
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def valuation(series, window=1250):
    """Where the latest reading sits in its own history (about five years)."""
    vals = [v for v in series if v is not None and v > 0]
    if not vals or series[-1] is None or series[-1] <= 0:
        return None
    hist = vals[-window:]
    s = sorted(hist)
    return {
        "cur": series[-1], "pct": percentile_rank(hist, series[-1]), "n": len(hist),
        "min": s[0], "p25": quantile(s, 0.25), "med": quantile(s, 0.5),
        "p75": quantile(s, 0.75), "max": s[-1],
        # Trimmed range for drawing: a few days of collapsed earnings can push a P/E
        # into the hundreds and flatten everything else on the scale.
        "lo": quantile(s, 0.02), "hi": quantile(s, 0.98),
    }


def implied_eps(closes, pes):
    """Index earnings per unit, backed out of the published P/E (close / P/E).

    NSE's P/E uses trailing four-quarter earnings, so this is trailing earnings.
    Days with a missing or negative P/E give None.
    """
    return [c / p if p is not None and p > 0 else None for c, p in zip(closes, pes)]


def ratio_over(dates, values, days, at=None, not_before=None):
    """values[at] divided by the value `days` calendar days earlier, or None.

    Uses the last reading on or before the earlier date, and gives up if that
    reading is missing, more than ten days stale, or dated before `not_before`.
    """
    at = len(values) - 1 if at is None else at
    if at < 0 or values[at] is None:
        return None
    target = date.fromisoformat(dates[at]) - timedelta(days=days)
    i = bisect_right(dates, target.isoformat()) - 1
    if i < 0 or values[i] is None or values[i] <= 0 or (target - date.fromisoformat(dates[i])).days > 10:
        return None
    if not_before and dates[i] < not_before:
        return None  # the earlier reading is on a different basis
    return values[at] / values[i]


def trend(values):
    """Up: price above its 50-day average, which is above the 200-day. Down: the reverse."""
    if len(values) < 200:
        return {"state": None, "d50": None, "d200": None}
    m50, m200, last = sum(values[-50:]) / 50, sum(values[-200:]) / 200, values[-1]
    if last > m50 > m200:
        state = "up"
    elif last < m50 < m200:
        state = "down"
    else:
        state = "mixed"
    return {"state": state, "d50": (last / m50 - 1) * 100, "d200": (last / m200 - 1) * 100}


def off_high(values, window=252):
    """Percent below the highest close of the last year (0 means at the high)."""
    recent = values[-window:]
    return (values[-1] / max(recent) - 1) * 100 if recent else None


def rotation(values, bench, tail=6, step=5, fast=10, slow=65, mom=10):
    """Relative-rotation coordinates against a benchmark.

    strength  = 100 * fast average of (index / benchmark) over its slow average
    momentum  = 100 * strength over its own recent average
    Above 100 on both axes means leading and still gaining. Returns the last
    `tail` points, `step` trading days apart, oldest first.
    """
    n = min(len(values), len(bench))
    if n < slow + mom + tail * step:
        return None
    rs = [values[i - n] / bench[i - n] for i in range(n)]
    f, s = sma(rs, fast), sma(rs, slow)
    ratio = [100 * f[i] / s[i] for i in range(slow - 1, n)]
    avg = sma(ratio, mom)
    pts = []
    for k in range(tail - 1, -1, -1):
        i = len(ratio) - 1 - k * step
        if i < 0 or avg[i] is None:
            return None
        pts.append([round(ratio[i], 2), round(100 * ratio[i] / avg[i], 2)])
    return pts


def adjusted_closes(closes, factors):
    """Restate a price series for splits and bonuses.

    factors[i] is the share-count multiplier that took effect on day i (1 on a
    normal day). Every close before that day is divided by it, so the series is
    continuous in today's share terms.
    """
    out = [0.0] * len(closes)
    scale = 1.0
    for i in range(len(closes) - 1, -1, -1):
        out[i] = closes[i] / scale
        scale *= factors[i]
    return out
