"""stats.html: how many updates were detected per day, month, year and weekday, and how the monitored URLs grew.

The charts are SVG drawn here at build time (no script, no library); a value is shown by the browser's own tooltip
(<title>), above the bar where there are few bars, and in the lists of the page. An update = a row of `updates` that is
not the first snapshot of a site; days are JST days of the detection."""
import html
from collections import Counter
from datetime import date, timedelta

from markupsafe import Markup

from common import SUMMARY_INITIAL
from dashboard_text import jst_datetime

DAILY_SPAN = 90                                   # days in the daily chart
YOUBI = "月火水木金土日"
PLOT_H, TOP, BOTTOM, RIGHT = 180, 18, 22, 44      # the scale is on the RIGHT: a chart that scrolls starts at its right end


def _scale(highest):
    """(top of the axis, step): clean numbers, at most four steps."""
    step = 1
    while True:
        for s in (step, 2 * step, 5 * step):
            if highest <= 4 * s:
                return max(1, int(-(-highest // s))) * s, s
        step *= 10


def _y(value, top):
    return TOP + PLOT_H * (1 - value / top)


def _pct(x, width):
    return f"{100 * x / width:.3f}%"


def _frame(width, top, step, label, body):
    """The chart fills the width of its box: x positions are percentages of the plot (`_pct`), heights and text stay
    in pixels, so the text never grows with the screen. `width` (pixels) is the narrowest the plot may become: below
    it the box scrolls sideways. The scale sits in the RIGHT pixels to the right of the plot (padding of
    .stat-chart; the SVG overflows into it)."""
    grid = []
    for v in range(0, top + 1, step):
        y = _y(v, top)
        grid.append(f'<line class="st-grid" x1="0" y1="{y:.1f}" x2="100%" y2="{y:.1f}"/>'
                    f'<svg x="100%" overflow="visible"><text class="st-tick" x="6" y="{y + 4:.1f}">{v:,}</text></svg>')
    height = TOP + PLOT_H + BOTTOM
    return Markup(f'<div class="stat-chart" style="min-width:{width + RIGHT}px;padding-right:{RIGHT}px">'
                  f'<svg width="100%" height="{height}" overflow="visible" role="img" aria-label="{html.escape(label)}">'
                  f'{"".join(grid)}{body}</svg></div>')


def bar_chart(label, bars, slot, width_of_bar, values=True, sundays=()):
    """bars: [(axis label or "", tooltip, value, value text)], oldest first. values=False: no number above the bars.
    `sundays`: indexes of the bars drawn in the Sunday colour. `slot` = the narrowest slot of a bar (pixels); a bar
    keeps `width_of_bar` pixels and stands in the middle of its slot however wide the slot becomes."""
    top, step = _scale(max([b[2] for b in bars] + [1]))
    base, body, n = TOP + PLOT_H, [], len(bars)
    half = width_of_bar / 2
    for i, (axis, tip, value, text) in enumerate(bars):
        y = _y(value, top)
        r = min(4, half, base - y)
        shape = ""
        if value > 0:      # rounded at the data end, square at the baseline; drawn around the slot's centre
            shape = (f'<path class="st-bar{" st-sun" if i in sundays else ""}" d="M{-half:.1f},{base}V{y + r:.1f}q0,{-r:.1f} {r:.1f},{-r:.1f}'
                     f'h{width_of_bar - 2 * r:.1f}q{r:.1f},0 {r:.1f},{r:.1f}V{base}z"/>')
        number = f'<text class="st-value" x="0" y="{y - 4:.1f}">{text}</text>' if values else ""
        body.append(f'<g><title>{html.escape(tip)}</title><rect class="st-hit" x="{_pct(i, n)}" y="{TOP}" '
                    f'width="{_pct(1, n)}" height="{PLOT_H}"/>'
                    f'<svg x="{_pct(i + 0.5, n)}" overflow="visible">{shape}{number}</svg></g>')
        if axis:
            centered = values
            x = _pct(i + 0.5, n) if centered else _pct(i, n)
            body.append(f'<text class="st-tick{" st-mid" if centered else ""}" x="{x}" y="{base + 15}">{axis}</text>')
    return _frame(slot * n, top, step, label, "".join(body))


def line_chart(label, points, width=640):
    """A step line over consecutive days. points: [(date, value)], oldest first. The line is drawn in day units and
    stretched to the width (the stroke keeps its width)."""
    top, step = _scale(max([v for _, v in points] + [1]))
    n = max(1, len(points))
    path = "".join((f"M0,{_y(v, top):.1f}" if i == 0 else f"V{_y(v, top):.1f}") + f"H{i + 1}"
                   for i, (_, v) in enumerate(points))
    (first_day, first), (last_day, last) = points[0], points[-1]
    base, height = TOP + PLOT_H, TOP + PLOT_H + BOTTOM
    body = (f'<svg width="100%" height="{height}" viewBox="0 0 {n} {height}" preserveAspectRatio="none" overflow="visible">'
            f'<path class="st-line" vector-effect="non-scaling-stroke" d="{path}"/></svg>'
            f'<text class="st-value st-start" x="2" y="{_y(first, top) - 6:.1f}">{first:,}</text>'
            f'<svg x="100%" overflow="visible"><text class="st-value st-end" x="-2" y="{_y(last, top) - 6:.1f}">{last:,}</text>'
            f'<text class="st-tick st-end" x="0" y="{base + 15}">{last_day:%Y/%m/%d}</text></svg>'
            f'<text class="st-tick" x="0" y="{base + 15}">{first_day:%Y/%m/%d}</text>')
    hits = "".join(f'<rect class="st-hit" x="{_pct(i, n)}" y="{TOP}" width="{_pct(1, n)}" height="{PLOT_H}">'
                   f'<title>{d.isoformat()}: {v:,} 件</title></rect>' for i, (d, v) in enumerate(points))
    return _frame(width, top, step, label, body + hits)


def _days(first, last):
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def build_stats(configured: list, updates: list, today: date) -> dict:
    """Everything stats.html shows. `configured` = the sites of config.yaml, `today` = the JST date of the build."""
    counts, first_seen, first = Counter(), {}, today
    for u in updates:
        try:
            day = jst_datetime(u["created_at"]).date()
        except (KeyError, ValueError, TypeError):
            continue
        slug = u.get("site_slug")
        first = min(first, day)
        first_seen[slug] = min(day, first_seen.get(slug, day))
        if u.get("summary") != SUMMARY_INITIAL:
            counts[day] += 1

    slugs = {s["slug"]: s for s in configured}
    active = [s for s in slugs.values() if not s.get("paused")]
    result = {"monitored": len(active), "paused": len(slugs) - len(active), "total": sum(counts.values()),
              "since": first.isoformat(), "daily_span": DAILY_SPAN}

    span = _days(max(first, today - timedelta(days=DAILY_SPAN - 1)), today)
    name = {d: f"{d.isoformat()}（{YOUBI[d.weekday()]}）" for d in span}
    result["daily_chart"] = bar_chart(
        "日別の更新検知件数", [(f"{d.month}/{d.day}" if d.weekday() == 0 else "", f"{name[d]}: {counts[d]:,} 件",
                               counts[d], "") for d in span], slot=10, width_of_bar=8, values=False,
        sundays={i for i, d in enumerate(span) if d.weekday() == 6})
    result["daily"] = [(name[d], counts[d]) for d in reversed(span)]

    def periods(title, key_of, axis_of, label_of, slot):
        sums = Counter()
        for d in _days(first, today):     # periods without an update are shown too
            sums[key_of(d)] += counts[d]
        keys = sorted(sums)
        chart = bar_chart(title, [(axis_of(k), f"{label_of(k)}: {sums[k]:,} 件", sums[k], f"{sums[k]:,}") for k in keys],
                          slot=slot, width_of_bar=24)
        return chart, [(label_of(k), sums[k]) for k in reversed(keys)]

    this_month, this_year = (today.year, today.month), today.year
    result["monthly_chart"], result["monthly"] = periods(
        "月別の更新検知件数", lambda d: (d.year, d.month), lambda k: f"{k[0]}/{k[1]}",
        lambda k: f"{k[0]}年{k[1]}月" + ("（途中）" if k == this_month else ""), slot=64)
    result["yearly_chart"], result["yearly"] = periods(
        "年別の更新検知件数", lambda d: d.year, lambda k: f"{k}年",
        lambda k: f"{k}年" + (f"（{first.month}/{first.day}から）" if k == first.year else "")
        + ("（途中）" if k == this_year else ""), slot=80)

    # Averages over whole days only: the first day of the record and today are partial.
    whole = _days(first, today)[1:-1]
    weekday = []
    for i, youbi in enumerate(YOUBI):
        values = [counts[d] for d in whole if d.weekday() == i]
        weekday.append((youbi, sum(values) / len(values) if values else 0))
    result["weekday_chart"] = bar_chart(
        "曜日別の1日あたりの平均件数", [(y, f"{y}曜日: 平均 {v:.1f} 件", v, f"{v:.0f}") for y, v in weekday],
        slot=48, width_of_bar=24)
    result["weekday"] = [(f"{y}曜日", f"{v:.1f}") for y, v in weekday]

    # When did the record of each currently monitored URL begin? (A site not fetched yet has no row and is not counted.)
    started = Counter(first_seen[s["slug"]] for s in active if s["slug"] in first_seen)
    total, points = 0, []
    for d in _days(first, today):
        total += started[d]
        points.append((d, total))
    result["growth_chart"] = line_chart("監視している URL 数の推移", points, width=320)
    return result
