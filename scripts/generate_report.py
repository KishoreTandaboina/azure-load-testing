#!/usr/bin/env python3
"""Build a self-contained HTML report (no external assets) from JMeter CSV results.

Works with the results.zip that Azure Load Testing produces (one CSV per engine).
Also writes summary.md next to the HTML so the pipeline can show it on the run page.
"""
import argparse
import csv
import html
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

BUCKET_SECONDS = 10


def percentile(sorted_values, pct):
    if not sorted_values:
        return 0
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def read_samples(results_dir: Path):
    samples = []
    for path in sorted(results_dir.rglob("*.csv")):
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"timeStamp", "elapsed", "label", "success"} <= set(reader.fieldnames):
                continue
            for row in reader:
                try:
                    samples.append({
                        "ts": int(row["timeStamp"]),
                        "elapsed": int(row["elapsed"]),
                        "label": row["label"],
                        "ok": row["success"].strip().lower() == "true",
                        "code": row.get("responseCode", ""),
                        "message": row.get("responseMessage", ""),
                        "failure": row.get("failureMessage", ""),
                        "threads": int(row.get("allThreads") or 0),
                        "engine": path.stem,
                    })
                except ValueError:
                    continue
    return samples


def stats(rows, duration_s):
    times = sorted(r["elapsed"] for r in rows)
    errors = sum(1 for r in rows if not r["ok"])
    return {
        "samples": len(rows),
        "error_pct": 100 * errors / len(rows) if rows else 0,
        "avg": sum(times) / len(times) if times else 0,
        "p50": percentile(times, 50),
        "p90": percentile(times, 90),
        "p95": percentile(times, 95),
        "p99": percentile(times, 99),
        "max": times[-1] if times else 0,
        "rps": len(rows) / duration_s if duration_s else 0,
    }


def timeline(samples, start):
    buckets = defaultdict(list)
    for s in samples:
        buckets[int((s["ts"] - start) / 1000 // BUCKET_SECONDS)].append(s)
    points = []
    for index in sorted(buckets):
        rows = buckets[index]
        times = sorted(r["elapsed"] for r in rows)
        points.append({
            "t": index * BUCKET_SECONDS,
            "avg": sum(times) / len(times),
            "p95": percentile(times, 95),
            "rps": len(rows) / BUCKET_SECONDS,
            "err": 100 * sum(1 for r in rows if not r["ok"]) / len(rows),
            "users": max(r["threads"] for r in rows),
        })
    return points


def svg_chart(title, points, series, unit):
    width, height, left, bottom, top = 520, 220, 50, 28, 26
    if len(points) < 2:
        return f"<div class='chart'><h3>{html.escape(title)}</h3><p>Not enough data.</p></div>"
    xmax = points[-1]["t"] or 1
    ymax = max(p[key] for _, key, _ in series for p in points) or 1
    plot_w, plot_h = width - left - 10, height - bottom - top

    def xy(p, key):
        return left + p["t"] / xmax * plot_w, top + plot_h - p[key] / ymax * plot_h

    parts = [f"<svg viewBox='0 0 {width} {height}' role='img' aria-label='{html.escape(title)}'>"]
    for i in range(5):
        y = top + plot_h * i / 4
        parts.append(f"<line x1='{left}' y1='{y:.1f}' x2='{width - 10}' y2='{y:.1f}' class='grid'/>")
        parts.append(f"<text x='{left - 6}' y='{y + 4:.1f}' class='axis' text-anchor='end'>{ymax * (4 - i) / 4:.0f}</text>")
    parts.append(f"<text x='{left}' y='{height - 8}' class='axis'>0s</text>")
    parts.append(f"<text x='{width - 10}' y='{height - 8}' class='axis' text-anchor='end'>{xmax}s</text>")
    for index, (name, key, color) in enumerate(series):
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in (xy(p, key) for p in points))
        parts.append(f"<polyline points='{path}' fill='none' stroke='{color}' stroke-width='2'/>")
        parts.append(f"<text x='{left + 90 * index}' y='14' fill='{color}' class='axis'>&#9632; {html.escape(name)}</text>")
    parts.append("</svg>")
    return f"<div class='chart'><h3>{html.escape(title)} ({unit})</h3>{''.join(parts)}</div>"


def fmt(value, digits=0):
    return f"{value:,.{digits}f}"


def label_rows(samples, duration_s):
    by_label = defaultdict(list)
    for s in samples:
        by_label[s["label"]].append(s)
    rows = []
    for label in sorted(by_label):
        st = stats(by_label[label], duration_s)
        cls = " class='bad'" if st["error_pct"] > 0 else ""
        rows.append(
            f"<tr><td>{html.escape(label)}</td><td>{fmt(st['samples'])}</td><td{cls}>{st['error_pct']:.2f}%</td>"
            f"<td>{fmt(st['avg'])}</td><td>{fmt(st['p50'])}</td><td>{fmt(st['p90'])}</td>"
            f"<td>{fmt(st['p95'])}</td><td>{fmt(st['p99'])}</td><td>{fmt(st['max'])}</td><td>{st['rps']:.2f}</td></tr>"
        )
    return "".join(rows)


def error_rows(samples):
    counts = Counter(
        (s["label"], s["code"], (s["failure"] or s["message"])[:160]) for s in samples if not s["ok"]
    )
    if not counts:
        return "<p class='good'>No errors recorded.</p>"
    body = "".join(
        f"<tr><td>{html.escape(label)}</td><td>{html.escape(code)}</td><td>{html.escape(msg)}</td><td>{n:,}</td></tr>"
        for (label, code, msg), n in counts.most_common(20)
    )
    return f"<table><tr><th>Request</th><th>Code</th><th>Message</th><th>Count</th></tr>{body}</table>"


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>
body{{font:14px/1.45 Segoe UI,Arial,sans-serif;margin:0;background:#f4f6f8;color:#1f2933}}
header{{background:#0f4c81;color:#fff;padding:20px 32px}} header h1{{margin:0 0 4px;font-size:22px}}
main{{padding:24px 32px;max-width:1200px}} h2{{margin-top:32px}}
.cards{{display:flex;flex-wrap:wrap;gap:12px}}
.card{{background:#fff;border-radius:6px;padding:12px 18px;min-width:130px;box-shadow:0 1px 2px #0002}}
.card b{{display:block;font-size:22px}} .card span{{color:#52606d;font-size:12px}}
table{{border-collapse:collapse;background:#fff;width:100%;box-shadow:0 1px 2px #0002}}
th,td{{padding:6px 10px;text-align:right;border-bottom:1px solid #e4e7eb}} th:first-child,td:first-child{{text-align:left}}
th{{background:#e4e7eb}} .bad{{color:#b42318;font-weight:600}} .good{{color:#067647}}
.charts{{display:flex;flex-wrap:wrap;gap:16px}} .chart{{background:#fff;padding:8px 12px;border-radius:6px;box-shadow:0 1px 2px #0002}}
.chart h3{{margin:4px 0;font-size:14px}} svg{{width:520px;max-width:100%}}
.grid{{stroke:#e4e7eb}} .axis{{font-size:11px;fill:#52606d}}
</style></head><body>
<header><h1>{title}</h1><div>{subtitle}</div></header>
<main>
<div class="cards">{cards}</div>
<h2>Trends</h2><div class="charts">{charts}</div>
<h2>Per request</h2>
<table><tr><th>Request</th><th>Samples</th><th>Errors</th><th>Avg ms</th><th>p50</th><th>p90</th><th>p95</th><th>p99</th><th>Max</th><th>Req/s</th></tr>{rows}</table>
<h2>Errors</h2>{errors}
</main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--title", default="Load test report")
    parser.add_argument("--subtitle", default="")
    args = parser.parse_args()

    samples = read_samples(args.results_dir)
    if not samples:
        sys.exit(f"No JMeter CSV results found under {args.results_dir}")

    start = min(s["ts"] for s in samples)
    end = max(s["ts"] + s["elapsed"] for s in samples)
    duration = max((end - start) / 1000, 1)
    overall = stats(samples, duration)
    points = timeline(samples, start)
    engines = len({s["engine"] for s in samples})

    cards = [
        ("Samples", fmt(overall["samples"])),
        ("Error rate", f"{overall['error_pct']:.2f}%"),
        ("Avg response", f"{fmt(overall['avg'])} ms"),
        ("p95 response", f"{fmt(overall['p95'])} ms"),
        ("p99 response", f"{fmt(overall['p99'])} ms"),
        ("Throughput", f"{overall['rps']:.1f} req/s"),
        ("Peak users", fmt(max(p["users"] for p in points))),
        ("Duration", f"{fmt(duration)} s"),
    ]
    cards_html = "".join(f"<div class='card'><b>{v}</b><span>{k}</span></div>" for k, v in cards)

    charts = "".join([
        svg_chart("Response time", points, [("avg", "avg", "#0f4c81"), ("p95", "p95", "#d97706")], "ms"),
        svg_chart("Throughput", points, [("req/s", "rps", "#067647")], "req/s"),
        svg_chart("Error rate", points, [("errors", "err", "#b42318")], "%"),
        svg_chart("Active users", points, [("users", "users", "#6941c6")], "threads"),
    ])
    subtitle = " | ".join(filter(None, [args.subtitle, f"{engines} engine(s)",
                                        datetime.now(timezone.utc).strftime("generated %Y-%m-%d %H:%M UTC")]))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(PAGE.format(
        title=html.escape(args.title), subtitle=html.escape(subtitle), cards=cards_html, charts=charts,
        rows=label_rows(samples, duration), errors=error_rows(samples)), encoding="utf-8")

    summary = [f"# {args.title}", "", args.subtitle, "",
               "| Metric | Value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in cards]
    args.output.with_name("summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"Wrote {args.output} ({overall['samples']} samples, {overall['error_pct']:.2f}% errors)")


if __name__ == "__main__":
    main()
