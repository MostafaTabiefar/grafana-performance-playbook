#!/usr/bin/env python3
"""Compare two ds_timing.py result files (before / after) panel by panel.

    python -I tools/compare_timing.py work/timing-before.json work/timing-after.json [--md out.md]
                                      [--regress-pct 20 --regress-ms 200] [--fail-on-regression]

Matches panels by key (the panel id, or id[value] for a repeated copy). For each one it prints the median before and after, the change in ms and %,
and the row counts. A row count that changed is flagged: the change may have changed the result,
not only the speed (or the data moved between runs: re-time both close together).
A panel is a regression when it is slower by more than --regress-pct AND more than --regress-ms.
Standard library only; reads local files only.
"""
import argparse
import json
import sys


def load(path):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if doc.get("tool") != "ds_timing.py":
        raise ValueError(f"{path} is not a ds_timing.py output")
    return doc


def compare(before, after, regress_pct=20.0, regress_ms=200.0):
    key = lambda p: p.get("key") or str(p["panel_id"])  # noqa: E731
    b = {key(p): p for p in before["panels"]}
    a = {key(p): p for p in after["panels"]}
    rows, notes = [], []
    if before.get("range") != after.get("range"):
        notes.append(f"time ranges differ: {before.get('range')} vs {after.get('range')}")
    if before.get("variables") != after.get("variables"):
        notes.append("variable sets differ: the runs are not like for like")
    def order(k):
        head = k.split("[")[0]
        return (0, int(head), k) if head.isdigit() else (1, 0, k)
    for pid in sorted(set(b) | set(a), key=order):
        pb, pa = b.get(pid), a.get(pid)
        r = {"panel_id": pid, "title": (pa or pb).get("title", ""), "before_ms": None, "after_ms": None,
             "delta_ms": None, "delta_pct": None, "rows_before": None, "rows_after": None, "flags": []}
        if pb and pb.get("median_ms") is not None:
            r["before_ms"], r["rows_before"] = pb["median_ms"], pb.get("rows")
        if pa and pa.get("median_ms") is not None:
            r["after_ms"], r["rows_after"] = pa["median_ms"], pa.get("rows")
        if pb is None:
            r["flags"].append("new panel")
        elif pa is None:
            r["flags"].append("removed")
        elif pa.get("median_ms") is None and pb.get("median_ms") is not None:
            r["flags"].append("not timed after (reuses a panel now?)")
        if r["before_ms"] is not None and r["after_ms"] is not None:
            r["delta_ms"] = round(r["after_ms"] - r["before_ms"], 1)
            r["delta_pct"] = round(100.0 * r["delta_ms"] / r["before_ms"], 1) if r["before_ms"] else None
            if r["delta_pct"] is not None and r["delta_pct"] > regress_pct and r["delta_ms"] > regress_ms:
                r["flags"].append("REGRESSION")
            if r["rows_before"] != r["rows_after"]:
                r["flags"].append("rows changed")
        if (pa and pa.get("errors")) or (pb and pb.get("errors")):
            r["flags"].append("errors " + ("after" if pa and pa.get("errors") else "before"))
        rows.append(r)
    tb = before.get("sum_median_ms_on_load") or 0
    ta = after.get("sum_median_ms_on_load") or 0
    total = {"before_ms": tb, "after_ms": ta, "delta_ms": round(ta - tb, 1),
             "delta_pct": round(100.0 * (ta - tb) / tb, 1) if tb else None}
    return rows, total, notes


def fmt(v, suffix=""):
    return "-" if v is None else f"{v}{suffix}"


def render(rows, total, notes, md=False):
    head = ["panel", "title", "before ms", "after ms", "delta ms", "delta %", "rows before", "rows after", "flags"]
    data = [[fmt(r["panel_id"]), r["title"][:40], fmt(r["before_ms"]), fmt(r["after_ms"]), fmt(r["delta_ms"]),
             fmt(r["delta_pct"]), fmt(r["rows_before"]), fmt(r["rows_after"]), ", ".join(r["flags"])] for r in rows]
    summary = (f"Sum of medians on load: {total['before_ms']} ms -> {total['after_ms']} ms "
               f"({fmt(total['delta_pct'], ' %')}). This is query load, not page time.")
    if md:
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(c.replace("|", "\\|") for c in row) + " |" for row in data]
        return "\n".join(["# Timing comparison", ""] + [f"- Note: {n}" for n in notes] + ["", summary, ""] + out) + "\n"
    widths = [max(len(head[i]), *(len(row[i]) for row in data)) if data else len(head[i]) for i in range(len(head))]
    line = lambda cells: "  ".join(c.ljust(w) for c, w in zip(cells, widths))  # noqa: E731
    return "\n".join([f"note: {n}" for n in notes] + [line(head)] + [line(r) for r in data] + [summary])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--md")
    ap.add_argument("--regress-pct", type=float, default=20.0)
    ap.add_argument("--regress-ms", type=float, default=200.0)
    ap.add_argument("--fail-on-regression", action="store_true")
    a = ap.parse_args(argv)
    try:
        rows, total, notes = compare(load(a.before), load(a.after), a.regress_pct, a.regress_ms)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(render(rows, total, notes))
    if a.md:
        with open(a.md, "w", encoding="utf-8") as fh:
            fh.write(render(rows, total, notes, md=True))
    if a.fail_on_regression and any("REGRESSION" in r["flags"] for r in rows):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
