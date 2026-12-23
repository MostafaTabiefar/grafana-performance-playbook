"""Read a Grafana dashboard JSON file into one simple model.

Accepted inputs:
- a classic dashboard (`{"panels": [...], "templating": {...}}`)
- the classic API wrapper (`{"dashboard": {...}, "meta": {...}}`)
- a schema v2 resource (`{"apiVersion": ..., "kind": "Dashboard", "spec": {...}}`) or a bare v2 spec
  (`{"elements": {...}, "layout": {...}}`). v2 support is best effort: it was written from the v2beta1 /
  v2 shapes in the Grafana docs and checked on synthetic files only.

Standard library only. Nothing here touches the network.
"""
import json
import re
from pathlib import Path

DASHBOARD_DS = "-- Dashboard --"
MIXED_DS = "-- Mixed --"
EXPR_TYPES = {"__expr__", "expression"}


class Target:
    def __init__(self, ref_id, ds_type, ds_uid, raw, sql, hidden, panel_ref=None):
        self.ref_id = ref_id
        self.ds_type = ds_type or ""
        self.ds_uid = ds_uid or ""
        self.raw = raw            # the target as stored in the dashboard (replayed by ds_timing.py)
        self.sql = sql or ""
        self.hidden = hidden
        self.panel_ref = panel_ref  # panel id this target reuses (Dashboard data source)


class Panel:
    def __init__(self):
        self.id = None
        self.title = ""
        self.type = ""
        self.ds_type = ""
        self.ds_uid = ""
        self.targets = []
        self.max_data_points = None
        self.interval = None
        self.time_from = None
        self.time_shift = None
        self.cache_timeout = None
        self.transformations = []
        self.repeat = None
        self.library_uid = None
        self.collapsed_row = None   # title of the collapsed row that holds the panel, else None
        self.row = None             # title of the row (open or collapsed) that holds the panel
        self.options = {}
        self.legacy_alert = False


class Variable:
    def __init__(self):
        self.name = ""
        self.type = ""
        self.refresh = None        # "load", "time", "never", or None
        self.include_all = False
        self.all_value = None
        self.multi = False
        self.query = ""
        self.ds_type = ""
        self.regex = ""
        self.option_count = 0


class Dashboard:
    def __init__(self):
        self.schema = "classic"
        self.title = ""
        self.uid = ""
        self.refresh = ""
        self.time_from = ""
        self.time_to = ""
        self.panels = []
        self.rows = []             # (title, collapsed, repeat)
        self.variables = []


def load(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    return parse(json.loads(text))


def parse(doc):
    if not isinstance(doc, dict):
        raise ValueError("dashboard JSON must be an object")
    if "dashboard" in doc and isinstance(doc["dashboard"], dict):
        doc = doc["dashboard"]
    if doc.get("kind") == "Dashboard" and isinstance(doc.get("spec"), dict):
        return _parse_v2(doc["spec"], doc.get("metadata") or {})
    if "elements" in doc and "layout" in doc:
        return _parse_v2(doc, {})
    if "panels" in doc or "templating" in doc or "rows" in doc:
        return _parse_classic(doc)
    raise ValueError("not a Grafana dashboard: no panels, templating or v2 elements found")


# ---------------------------------------------------------------- classic

def _ds(value):
    """Return (type, uid) from a classic datasource field (object, legacy name string or None)."""
    if isinstance(value, dict):
        return value.get("type") or "", value.get("uid") or ""
    if isinstance(value, str):
        if value in (DASHBOARD_DS, MIXED_DS):
            return "datasource", value
        return "", value          # legacy: a name, or a variable such as ${ds}
    return "", ""


def _sql_of(t):
    for key in ("rawSql", "rawQuery", "query", "expr"):
        v = t.get(key)
        if isinstance(v, str) and v.strip():
            return v
    return ""


def _classic_panel(p, row_title, collapsed_title):
    panel = Panel()
    panel.id = p.get("id")
    panel.title = p.get("title") or ""
    panel.type = p.get("type") or ""
    panel.ds_type, panel.ds_uid = _ds(p.get("datasource"))
    panel.max_data_points = p.get("maxDataPoints")
    panel.interval = p.get("interval")
    panel.time_from = p.get("timeFrom")
    panel.time_shift = p.get("timeShift")
    panel.cache_timeout = p.get("cacheTimeout")
    panel.transformations = [x.get("id", "") for x in p.get("transformations") or [] if isinstance(x, dict)
                             and not x.get("disabled")]
    panel.repeat = p.get("repeat") or None
    lib = p.get("libraryPanel")
    panel.library_uid = lib.get("uid") if isinstance(lib, dict) else None
    panel.row = row_title
    panel.collapsed_row = collapsed_title
    panel.options = p.get("options") if isinstance(p.get("options"), dict) else {}
    panel.legacy_alert = isinstance(p.get("alert"), dict)
    for t in p.get("targets") or []:
        if not isinstance(t, dict):
            continue
        ttype, tuid = _ds(t.get("datasource")) if t.get("datasource") else (panel.ds_type, panel.ds_uid)
        panel_ref = t.get("panelId") if panel.ds_uid == DASHBOARD_DS or tuid == DASHBOARD_DS else None
        panel.targets.append(Target(t.get("refId") or "A", ttype, tuid, t, _sql_of(t), bool(t.get("hide")), panel_ref))
    return panel


def _parse_classic(d):
    dash = Dashboard()
    dash.title = d.get("title") or ""
    dash.uid = d.get("uid") or ""
    dash.refresh = d.get("refresh") or ""
    t = d.get("time") or {}
    dash.time_from, dash.time_to = t.get("from") or "", t.get("to") or ""
    row_title = None
    for p in d.get("panels") or []:
        if not isinstance(p, dict):
            continue
        if p.get("type") == "row":
            row_title = p.get("title") or "(row)"
            collapsed = bool(p.get("collapsed"))
            dash.rows.append((row_title, collapsed, p.get("repeat") or None))
            for child in p.get("panels") or []:   # nested panels exist only when the row is collapsed
                if isinstance(child, dict):
                    dash.panels.append(_classic_panel(child, row_title, row_title))
            continue
        dash.panels.append(_classic_panel(p, row_title, None))
    for v in (d.get("templating") or {}).get("list") or []:
        if not isinstance(v, dict):
            continue
        var = Variable()
        var.name = v.get("name") or ""
        var.type = v.get("type") or ""
        var.refresh = {1: "load", 2: "time", 0: "never"}.get(v.get("refresh"))
        var.include_all = bool(v.get("includeAll"))
        var.all_value = v.get("allValue") or None
        var.multi = bool(v.get("multi"))
        q = v.get("query")
        var.query = (q.get("rawSql") or q.get("query") or "") if isinstance(q, dict) else (q or "")
        var.query = var.query if isinstance(var.query, str) else ""
        var.ds_type, _ = _ds(v.get("datasource"))
        var.regex = v.get("regex") or ""
        var.option_count = len(v.get("options") or [])
        dash.variables.append(var)
    return dash


# ---------------------------------------------------------------- schema v2 (best effort)

def _v2_query(pq):
    """A v2 PanelQuery spec -> (type, uid, flat target dict)."""
    spec = pq.get("spec") if isinstance(pq.get("spec"), dict) else pq
    q = spec.get("query") or {}
    inner = q.get("spec") if isinstance(q.get("spec"), dict) else {}
    ds = spec.get("datasource") or q.get("datasource") or {}
    ds_type = ds.get("type") or q.get("group") or q.get("kind") or ""
    ds_uid = ds.get("uid") or ds.get("name") or ""
    flat = dict(inner)
    flat["refId"] = spec.get("refId") or "A"
    if spec.get("hidden"):
        flat["hide"] = True
    return ds_type, ds_uid, flat


def _walk_layout(layout, row_title, collapsed_title, out, rows):
    if not isinstance(layout, dict):
        return
    kind = layout.get("kind")
    spec = layout.get("spec") or {}
    if kind in ("GridLayout", "AutoGridLayout"):
        for item in spec.get("items") or []:
            ispec = item.get("spec") or {}
            el = ispec.get("element") or {}
            if el.get("name"):
                out.append((el["name"], row_title, collapsed_title, (ispec.get("repeat") or {}).get("value")))
    elif kind == "RowsLayout":
        for r in spec.get("rows") or []:
            rs = r.get("spec") or {}
            title = rs.get("title") or "(row)"
            collapsed = bool(rs.get("collapse"))
            rows.append((title, collapsed, (rs.get("repeat") or {}).get("value")))
            _walk_layout(rs.get("layout"), title, title if collapsed else collapsed_title, out, rows)
    elif kind == "TabsLayout":
        for i, tab in enumerate(spec.get("tabs") or []):
            ts = tab.get("spec") or {}
            title = "tab: " + (ts.get("title") or str(i))
            # only the selected tab (the first one by default) runs queries on load
            _walk_layout(ts.get("layout"), title, title if i > 0 else collapsed_title, out, rows)


def _parse_v2(spec, metadata):
    dash = Dashboard()
    dash.schema = "v2"
    dash.title = spec.get("title") or ""
    dash.uid = metadata.get("name") or ""
    ts = spec.get("timeSettings") or {}
    dash.refresh = ts.get("autoRefresh") or ""
    dash.time_from, dash.time_to = ts.get("from") or "", ts.get("to") or ""
    placed = []
    _walk_layout(spec.get("layout"), None, None, placed, dash.rows)
    elements = spec.get("elements") or {}
    seen = set()
    order = [(n, r, c, rep) for n, r, c, rep in placed] + [(n, None, None, None) for n in elements if n not in {p[0] for p in placed}]
    for name, row_title, collapsed_title, repeat in order:
        if name in seen or name not in elements:
            continue
        seen.add(name)
        el = elements[name]
        es = el.get("spec") or {}
        panel = Panel()
        panel.id = es.get("id")
        panel.title = es.get("title") or ""
        panel.row, panel.collapsed_row, panel.repeat = row_title, collapsed_title, repeat
        if el.get("kind") == "LibraryPanel":
            panel.type = "library-panel"
            panel.library_uid = (es.get("libraryPanel") or {}).get("uid") or "?"
            dash.panels.append(panel)
            continue
        viz = es.get("vizConfig") or {}
        panel.type = viz.get("group") or viz.get("kind") or ""
        vspec = viz.get("spec") or {}
        panel.options = vspec.get("options") if isinstance(vspec.get("options"), dict) else {}
        data = (es.get("data") or {}).get("spec") or {}
        qo = data.get("queryOptions") or {}
        panel.max_data_points = qo.get("maxDataPoints")
        panel.interval = qo.get("interval")
        panel.time_from = qo.get("timeFrom")
        panel.time_shift = qo.get("timeShift")
        panel.cache_timeout = qo.get("cacheTimeout")
        panel.transformations = [(t.get("spec") or {}).get("id") or t.get("kind") or ""
                                 for t in data.get("transformations") or [] if not (t.get("spec") or {}).get("disabled")]
        for pq in data.get("queries") or []:
            ttype, tuid, flat = _v2_query(pq)
            panel_ref = flat.get("panelId") if ttype in ("datasource", "dashboard") or tuid == DASHBOARD_DS else None
            panel.targets.append(Target(flat["refId"], ttype, tuid, flat, _sql_of(flat), bool(flat.get("hide")), panel_ref))
        if panel.targets and not panel.ds_type:
            panel.ds_type, panel.ds_uid = panel.targets[0].ds_type, panel.targets[0].ds_uid
        dash.panels.append(panel)
    for v in spec.get("variables") or []:
        vs = v.get("spec") or {}
        var = Variable()
        var.name = vs.get("name") or ""
        var.type = (v.get("kind") or "").replace("Variable", "").lower()
        var.refresh = {"onDashboardLoad": "load", "onTimeRangeChanged": "time", "never": "never"}.get(vs.get("refresh"))
        var.include_all = bool(vs.get("includeAll"))
        var.all_value = vs.get("allValue") or None
        var.multi = bool(vs.get("multi"))
        q = vs.get("query") or {}
        qs = q.get("spec") if isinstance(q.get("spec"), dict) else q
        var.query = (qs.get("rawSql") or qs.get("query") or "") if isinstance(qs, dict) else str(qs or "")
        var.query = var.query if isinstance(var.query, str) else ""
        var.ds_type = (vs.get("datasource") or {}).get("type") or q.get("group") or ""
        var.regex = vs.get("regex") or ""
        var.option_count = len(vs.get("options") or [])
        dash.variables.append(var)
    return dash


# ---------------------------------------------------------------- helpers

VAR_RE = re.compile(r"\$\{(\w+)(?::[\w]+)?\}|\$(\w+)|\[\[(\w+)(?::\w+)?\]\]")


def variables_used(text):
    """Names of $var / ${var} / ${var:fmt} / [[var]] references in a string, macros excluded."""
    names = set()
    for m in VAR_RE.finditer(text or ""):
        name = m.group(1) or m.group(2) or m.group(3)
        if name and not name.startswith("__"):
            names.add(name)
    return names


def kind_of(ds_type):
    t = (ds_type or "").lower()
    if "mssql" in t or "sqlserver" in t:
        return "mssql"
    if "clickhouse" in t:
        return "clickhouse"
    if t in ("mysql", "postgres", "grafana-postgresql-datasource", "grafana-mysql-datasource"):
        return "sql"
    return t
