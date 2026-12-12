"""Server-side charts (PNG) with matplotlib, so the dashboard works without internet."""
import io
from collections import OrderedDict
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, ORANGE, GREY, RED = "#2563eb", "#ea580c", "#9ca3af", "#dc2626"


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", alpha=0.25)


def empty(msg="No data yet"):
    fig, ax = plt.subplots(figsize=(7, 2.6))
    ax.axis("off")
    ax.text(0.5, 0.5, msg, ha="center", va="center", color="#6b7280", fontsize=12)
    return _png(fig)


def attendance_trend(rows, period="week"):
    """rows: (started_at, present, enrolled). Groups into day / week / month and plots the attendance rate."""
    if not rows:
        return empty()
    groups = OrderedDict()
    for started, present, enrolled in sorted(rows):
        d = datetime.strptime(started[:10], "%Y-%m-%d")
        if period == "day":
            key = d.strftime("%b %d")
        elif period == "month":
            key = d.strftime("%b %Y")
        else:
            key = "Wk of " + (d - timedelta(days=d.weekday())).strftime("%b %d")
        p, e = groups.get(key, (0, 0))
        groups[key] = (p + present, e + enrolled)
    labels = list(groups)
    rates = [100 * p / e if e else 0 for p, e in groups.values()]
    fig, ax = plt.subplots(figsize=(8, 3))
    bars = ax.bar(labels, rates, color=BLUE, width=0.6)
    for b, r in zip(bars, rates):
        ax.text(b.get_x() + b.get_width() / 2, r + 1, f"{r:.0f}%", ha="center", fontsize=8)
    ax.set_ylim(0, 110)
    ax.set_ylabel("Attendance rate (%)")
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right", fontsize=8)
    _style(ax)
    return _png(fig)


def occupancy_timeline(rows, present=None):
    """rows: (recorded_at, people)."""
    if not rows:
        return empty("No camera readings yet")
    times = [datetime.strptime(r[0], "%Y-%m-%d %H:%M:%S") for r in rows]
    vals = [r[1] for r in rows]
    fig, ax = plt.subplots(figsize=(8, 2.8))
    ax.plot(times, vals, color=ORANGE, lw=1.6, label="Camera count")
    if present is not None:
        ax.axhline(present, color=BLUE, ls="--", lw=1.2, label=f"QR check-ins ({present})")
    ax.set_ylabel("People")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.autofmt_xdate()
    _style(ax)
    return _png(fig)


def occupancy_by_session(rows):
    """rows: (label, camera_avg, present)."""
    rows = [r for r in rows if r[1] is not None]
    if not rows:
        return empty("No camera readings yet")
    labels = [r[0] for r in rows]
    x = range(len(rows))
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.bar([i - 0.2 for i in x], [r[2] for r in rows], width=0.4, color=BLUE, label="QR check-ins")
    ax.bar([i + 0.2 for i in x], [r[1] for r in rows], width=0.4, color=ORANGE, label="Camera average")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=8)
    ax.set_ylabel("People")
    ax.legend(frameon=False, fontsize=8)
    _style(ax)
    return _png(fig)


def student_distribution(percents, threshold):
    if not percents:
        return empty()
    fig, ax = plt.subplots(figsize=(8, 2.8))
    bins = list(range(0, 101, 10))
    n, b, patches = ax.hist(percents, bins=bins, color=BLUE, edgecolor="white")
    for p, left in zip(patches, b[:-1]):
        if left < threshold:
            p.set_facecolor(RED)
    ax.axvline(threshold, color=RED, ls="--", lw=1)
    ax.set_xlabel("Attendance (%)")
    ax.set_ylabel("Students")
    _style(ax)
    return _png(fig)
