"""Offline tests for the tools. No network: the timing tool is driven with a fake client.

    python -I tests/test_tools.py        (or: python -I -m unittest discover -s tests)
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "tools"))

import compare_timing  # noqa: E402
import dash_lint  # noqa: E402
import ds_timing  # noqa: E402
import gfdash  # noqa: E402
import ini_check  # noqa: E402
import metrics_summary  # noqa: E402


def rules(findings):
    return {f.rule for f in findings}


def by_rule(findings, rule):
    return [f for f in findings if f.rule == rule]


class GfdashTests(unittest.TestCase):
    def test_classic_collapsed_row_panels_are_lazy(self):
        d = gfdash.load(FIX / "classic_slow.json")
        lazy = [p.id for p in d.panels if p.collapsed_row]
        self.assertEqual(lazy, [9])
        self.assertEqual(len(d.variables), 5)

    def test_api_wrapper_is_unwrapped(self):
        doc = json.loads((FIX / "classic_clean.json").read_text(encoding="utf-8"))
        d = gfdash.parse({"dashboard": doc, "meta": {"folderUid": "x"}})
        self.assertEqual(d.title, "Demo clean")

    def test_v2_elements_tabs_and_variables(self):
        d = gfdash.load(FIX / "v2_slow.json")
        self.assertEqual(d.schema, "v2")
        self.assertEqual(d.refresh, "5s")
        p2 = next(p for p in d.panels if p.id == 2)
        self.assertIsNotNone(p2.collapsed_row, "a panel on a non-default tab does not load first")
        self.assertEqual(d.variables[0].refresh, "time")
        self.assertIn("region", d.variables[0].query)

    def test_not_a_dashboard(self):
        with self.assertRaises(ValueError):
            gfdash.parse({"hello": 1})

    def test_variables_used_skips_macros(self):
        self.assertEqual(gfdash.variables_used("x IN ($a) AND ${b:csv} AND [[c]] AND $__timeFilter(t)"), {"a", "b", "c"})


class LintTests(unittest.TestCase):
    def setUp(self):
        self.inv, self.f = dash_lint.lint(gfdash.load(FIX / "classic_slow.json"))

    def test_inventory(self):
        self.assertEqual(self.inv["panels_on_load"], 11)
        self.assertEqual(self.inv["panels_in_collapsed_rows"], 1)
        self.assertEqual(self.inv["queries_reusing_a_panel"], 1)

    def test_expected_rules_fire(self):
        expected = {"GD03", "GD04", "GV01", "GV02", "GV04", "GV05", "GP01", "GP03", "GP04", "GP08",
                    "GQ00", "GQ01", "GQ02", "GQ03", "GQ04", "GQ05", "GQ06", "GQ07", "GQ09", "GQ10", "GQ12"}
        self.assertTrue(expected <= rules(self.f), expected - rules(self.f))

    def test_duplicate_query_found_despite_whitespace_and_comment(self):
        dup = by_rule(self.f, "GP08")
        self.assertEqual(len(dup), 1)
        self.assertIn("panel 5", dup[0].message)

    def test_repeat_with_include_all_is_high(self):
        self.assertEqual(by_rule(self.f, "GP01")[0].severity, "high")

    def test_collapsed_row_queries_not_counted_as_duplicates_or_on_load(self):
        self.assertEqual(self.inv["queries_on_load"], 11)

    def test_clean_dashboard_has_no_findings(self):
        _, f = dash_lint.lint(gfdash.load(FIX / "classic_clean.json"))
        self.assertEqual([x.as_dict() for x in f], [])

    def test_v2(self):
        _, f = dash_lint.lint(gfdash.load(FIX / "v2_slow.json"))
        self.assertTrue({"GD00", "GD03", "GQ01", "GV01", "GP02", "GP06"} <= rules(f), rules(f))

    def test_cli_json_md_and_fail_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            j, m = os.path.join(tmp, "l.json"), os.path.join(tmp, "l.md")
            with contextlib.redirect_stdout(io.StringIO()):
                code = dash_lint.main([str(FIX / "classic_slow.json"), "--json", j, "--md", m, "--fail-on", "high"])
                clean = dash_lint.main([str(FIX / "classic_clean.json"), "--fail-on", "low", "--quiet"])
            self.assertEqual(code, 1)
            self.assertEqual(clean, 0)
            self.assertEqual(json.loads(Path(j).read_text(encoding="utf-8"))[0]["inventory"]["panels_total"], 12)
            self.assertIn("| high | GD03 |", Path(m).read_text(encoding="utf-8"))

    def test_function_in_where(self):
        d = gfdash.parse({"panels": [{"id": 1, "type": "stat", "datasource": {"type": "mssql", "uid": "x"}, "targets": [
            {"refId": "A", "rawSql": "SELECT COUNT(*) FROM t WHERE CONVERT(date, created_at) = '2026-01-01'"}]}]})
        self.assertIn("GQ03", rules(dash_lint.lint(d)[1]))


class FakeClient:
    def __init__(self, rows=3, ms=None, fail_ref=None):
        self.bodies, self.rows, self.fail_ref = [], rows, fail_ref

    def post(self, body):
        self.bodies.append(body)
        results = {}
        for q in body["queries"]:
            if q["refId"] == self.fail_ref:
                results[q["refId"]] = {"error": "boom", "status": 400}
            else:
                results[q["refId"]] = {"frames": [{"schema": {"fields": [{"name": "v"}]}, "data": {"values": [list(range(self.rows))]}}]}
        return 12.5, 200, {"results": results}


class TimingTests(unittest.TestCase):
    NOW = 1_800_000_000_000

    def plan(self, **kw):
        d = gfdash.load(FIX / "classic_slow.json")
        values = kw.pop("values", {"region": ["north", "south"], "store": ["s1"]})
        return ds_timing.plan(d, values, self.NOW - 7 * 86400000, self.NOW, **kw)

    def test_time_parsing(self):
        self.assertEqual(ds_timing.to_epoch_ms("now-1h", self.NOW), self.NOW - 3600000)
        self.assertEqual(ds_timing.to_epoch_ms("now", self.NOW), self.NOW)
        self.assertEqual(ds_timing.to_epoch_ms("2026-01-01T00:00:00Z", self.NOW), 1767225600000)
        self.assertEqual(ds_timing.to_epoch_ms("1767225600000", self.NOW), 1767225600000)
        with self.assertRaises(ds_timing.UsageError):
            ds_timing.to_epoch_ms("yesterday", self.NOW)

    def test_interval(self):
        self.assertEqual(ds_timing.interval_ms(0, 3600000, 1000, None), 5000)
        self.assertEqual(ds_timing.interval_ms(0, 3600000, 1000, "1m"), 60000)

    def test_variables_formats(self):
        known = {"a", "m"}
        out, miss = ds_timing.interpolate("x IN ($m) AND y='${a}' AND z IN (${m:csv}) AND $__interval AND $other",
                                          {"a": ["v"], "m": ["p", "q'r"]}, {"__interval": "5m"}, "mssql", known, {"m"})
        self.assertEqual(out, "x IN ('p','q''r') AND y='v' AND z IN (p,q'r) AND 5m AND $other")
        self.assertEqual(miss, set())

    def test_single_value_of_multi_variable_is_quoted(self):
        out, _ = ds_timing.interpolate("r IN ($region)", {"region": ["north"]}, {}, "mssql", {"region"}, {"region"})
        self.assertEqual(out, "r IN ('north')")

    def test_plan_skips_reuse_writes_and_expands_repeat(self):
        items = {i["key"]: i for i in self.plan()}
        self.assertIn("refused", items["12"]["skipped"][0])
        self.assertEqual(items["12"]["queries"], [])
        self.assertIn("reuses panel 4", items["10"]["skipped"][0])
        self.assertIn("7[north]", items)
        self.assertIn("region = 'south'", items["7[south]"]["queries"][0]["rawSql"])
        self.assertTrue(items["9"]["lazy"])
        q = items["4"]["queries"][0]
        self.assertEqual(q["datasource"], {"type": "mssql", "uid": "mssql-demo"})
        self.assertIn("$__timeFilter(created_at)", q["rawSql"], "Grafana macros are left to the server")

    def test_missing_variable_is_reported_not_sent(self):
        items = {i["key"]: i for i in self.plan(values={})}
        self.assertEqual(items["4"]["queries"], [])
        self.assertIn("needs --var for region", items["4"]["skipped"][0])

    def test_run_with_fake_client(self):
        fake = FakeClient(rows=4, fail_ref="B")
        res = ds_timing.run(self.plan(panel_ids={4, 8}), fake, 2, 0, 1, log=lambda *_: None)
        self.assertEqual(len(fake.bodies), 4)
        r4 = next(r for r in res if r["key"] == "4")
        self.assertEqual((r4["median_ms"], r4["rows"], r4["errors"]), (12.5, 4, []))
        r8 = next(r for r in res if r["key"] == "8")
        self.assertTrue(r8["errors"])

    def test_client_url_is_only_ds_query(self):
        c = ds_timing.Client("https://grafana.example.com/sub/", "t0k3n")
        self.assertEqual(c.url, "https://grafana.example.com/sub/api/ds/query")
        with self.assertRaises(ds_timing.UsageError):
            ds_timing.Client("file:///etc/passwd", "x")

    def test_source_has_no_other_endpoint(self):
        src = (ROOT / "tools" / "ds_timing.py").read_text(encoding="utf-8")
        self.assertEqual(sorted(set(re.findall(r'"(/api/[^"]*)"', src))), ["/api/ds/query"])
        self.assertEqual(src.count("urlopen("), 1)
        self.assertNotIn('method="GET"', src)

    def test_dry_run_sends_nothing_and_token_never_printed(self):
        env = dict(os.environ)
        os.environ["GRAFANA_TOKEN"] = "secret-token-value"
        os.environ.pop("GRAFANA_URL", None)
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                code = ds_timing.main([str(FIX / "classic_slow.json"), "--dry-run", "--var", "region=a", "--var", "store=b"])
                code2 = ds_timing.main([str(FIX / "classic_slow.json")])
        finally:
            os.environ.clear()
            os.environ.update(env)
        self.assertEqual(code, 0)
        self.assertEqual(code2, 2)
        self.assertIn("Nothing was sent", buf.getvalue())
        self.assertNotIn("secret-token-value", buf.getvalue())


class CompareTests(unittest.TestCase):
    def doc(self, panels, total):
        return {"tool": "ds_timing.py", "range": "now-7d to now", "variables": ["region"], "sum_median_ms_on_load": total,
                "panels": panels}

    def test_compare(self):
        before = self.doc([{"key": "1", "panel_id": 1, "title": "a", "median_ms": 1000, "rows": 10, "errors": []},
                           {"key": "2", "panel_id": 2, "title": "b", "median_ms": 100, "rows": 5, "errors": []},
                           {"key": "3", "panel_id": 3, "title": "c", "median_ms": 50, "rows": 1, "errors": []}], 1150)
        after = self.doc([{"key": "1", "panel_id": 1, "title": "a", "median_ms": 200, "rows": 10, "errors": []},
                          {"key": "2", "panel_id": 2, "title": "b", "median_ms": 900, "rows": 6, "errors": []},
                          {"key": "3", "panel_id": 3, "title": "c", "median_ms": None, "rows": 0, "errors": []}], 1100)
        rows, total, notes = compare_timing.compare(before, after)
        r = {x["panel_id"]: x for x in rows}
        self.assertEqual(r["1"]["delta_pct"], -80.0)
        self.assertIn("REGRESSION", r["2"]["flags"])
        self.assertIn("rows changed", r["2"]["flags"])
        self.assertTrue(any("not timed after" in f for f in r["3"]["flags"]))
        self.assertEqual(total["delta_ms"], -50)
        self.assertIn("| 1 | a | 1000 | 200 |", compare_timing.render(rows, total, notes, md=True))

    def test_rejects_other_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "x.json")
            Path(p).write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                compare_timing.load(p)


class ServerTests(unittest.TestCase):
    def test_ini_check(self):
        values = ini_check.load(FIX / "grafana.ini", FIX / "grafana.env")
        found = {r for _, r, _, _ in ini_check.check(values)}
        self.assertTrue({"GS01", "GS05", "GS06", "GS09", "GS10", "GS11"} <= found, found)
        self.assertNotIn("GS02", found, "WAL was set through the env file")
        self.assertNotIn("GS04", found, "router_logging was set through the env file")

    def test_metrics_delta(self):
        now = metrics_summary.parse((FIX / "metrics_2.txt").read_text(encoding="utf-8"))
        since = metrics_summary.parse((FIX / "metrics_1.txt").read_text(encoding="utf-8"))
        rep = {fam: rows for fam, _, rows in metrics_summary.summarize(now, since)}
        top = rep["grafana_http_request_duration_seconds"][0]
        self.assertEqual(top[0][0], "/api/ds/query")
        self.assertEqual((top[1], top[2]), (300.0, 100.0))
        self.assertIn("grafana_plugin_request_duration_seconds", rep)
        self.assertIn("avg ms", metrics_summary.render(metrics_summary.summarize(now)))


if __name__ == "__main__":
    unittest.main(verbosity=1)
