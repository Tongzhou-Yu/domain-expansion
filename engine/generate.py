import argparse
import json
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import plotly.graph_objects as go
import yaml
from dotenv import load_dotenv
from pyzotero import zotero

DIR = Path(__file__).parent
UI_DIR = DIR / "ui"
ICON_DIR = UI_DIR / "icons"
BRIDGE_PORT = 8766

ACTIVE_MAP: Path | None = None
ACTIVE_CFG: dict | None = None


def load_map_config(path: Path) -> dict:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["_path"] = path.resolve()
    cfg["_dir"] = path.resolve().parent
    return cfg


def resolve_readme(cfg: dict) -> Path | None:
    rel = cfg.get("readme")
    if not rel:
        return None
    p = Path(rel)
    if not p.is_absolute():
        p = (cfg["_dir"] / p).resolve()
    return p if p.exists() else None


def resolve_output(cfg: dict) -> Path:
    if cfg.get("output"):
        return Path(cfg["output"]).resolve()
    repo = cfg["_dir"].parent if cfg["_dir"].name == "maps" else cfg["_dir"]
    return (repo / "output" / f"{cfg['id']}.html").resolve()


def parse_extra(extra: str, prefix: str = "") -> dict:
    d = {}
    for line in (extra or "").splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        if prefix and k.startswith(prefix):
            k = k[len(prefix):]
        d[k] = v.strip()
    return d


def item_year(data: dict) -> str:
    m = re.search(r"(?:19|20)\d{2}", str(data.get("date") or ""))
    return m.group(0) if m else ""


def authors_short(data: dict) -> str:
    creators = data.get("creators") or []
    authors = [c for c in creators if c.get("creatorType", "author") == "author"]
    if not authors:
        authors = creators
    names = []
    for c in authors:
        last = (c.get("lastName") or "").strip()
        if not last:
            full = (c.get("name") or "").strip()
            last = full.split()[-1] if full else ""
        if last:
            names.append(last)
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} & {names[1]}"
    return f"{names[0]} et al."


def item_title_short(data: dict) -> str:
    t = (data.get("shortTitle") or "").strip()
    if not t:
        t = re.sub(r"\s+", " ", (data.get("title") or "").strip())
        if ":" in t:
            t = t.split(":", 1)[0].strip()
    if len(t) > 48:
        t = t[:48].rsplit(" ", 1)[0]
    return t


def item_venue(data: dict) -> str:
    series = (data.get("series") or "").strip()
    if series and len(series) <= 28:
        return series
    for k in ("journalAbbreviation", "publicationTitle", "conferenceName"):
        v = (data.get(k) or "").strip()
        if v:
            return v if len(v) <= 42 else v[:42].rsplit(" ", 1)[0]
    proc = (data.get("proceedingsTitle") or "").strip()
    if proc:
        return proc if len(proc) <= 42 else proc[:42].rsplit(" ", 1)[0]
    return ""


def item_label(data: dict) -> str:
    who = authors_short(data)
    year = item_year(data)
    if who and year:
        return f"{who} {year}"
    if who:
        return who
    return (data.get("shortTitle") or data.get("title") or "")[:40]


def point_label(data: dict) -> str:
    cite = item_label(data)
    lines = [cite]
    title = item_title_short(data)
    if title and title.lower() not in cite.lower():
        lines.append(title)
    venue = item_venue(data)
    if venue:
        lines.append(f"<i>{venue}</i>")
    return "<br>".join(lines)


def resolve_collection(zot, cfg: dict) -> str:
    if cfg.get("collection_key"):
        return cfg["collection_key"]
    name = cfg.get("collection_name")
    if name:
        for c in zot.everything(zot.collections()):
            if c["data"].get("name") == name:
                return c["key"]
        raise ValueError(f"collection not found: {name}")
    env = os.environ.get("ZOTERO_COLLECTION")
    if env:
        return env
    raise ValueError("set collection_key or collection_name in map yaml")


def load_demo_items(cfg: dict):
    rel = cfg.get("demo_file", "example-items.json")
    p = Path(rel)
    if not p.is_absolute():
        p = (cfg["_dir"] / p).resolve()
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("points", []), data.get("calibrators", []), data.get("skipped", [])


def load_items(cfg: dict):
    if cfg.get("demo"):
        return load_demo_items(cfg)
    zot = zotero.Zotero(os.environ["ZOTERO_LIBRARY_ID"], "user", os.environ["ZOTERO_API_KEY"])
    col = resolve_collection(zot, cfg)
    raw = zot.everything(zot.collection_items(col))

    prefix = cfg.get("extra_prefix", "")
    xf = cfg["axes"]["x"]["field"]
    yf = cfg["axes"]["y"]["field"]
    cal = cfg.get("calibrator", {})
    cal_role = cal.get("role", "axis_calibrator")
    cal_axis = cal.get("axis_field", "axis")
    cal_note = cal.get("note_field", "axis_note")
    pf = cfg.get("points", {})
    note_f = pf.get("note_field", "note")
    marker_f = pf.get("marker_field", "marker")
    study_f = pf.get("is_study_field", "is_this_study")
    skip_roles = set(cfg.get("skip_roles", []))

    points, calibrators, skipped = [], [], []
    for it in raw:
        data = it["data"]
        if data.get("itemType") in ("attachment", "note"):
            continue
        ex = parse_extra(data.get("extra", ""), prefix)
        role = ex.get("role", "")
        if role in skip_roles:
            skipped.append(item_label(data))
            continue
        if role == cal_role:
            calibrators.append({
                "label": item_label(data),
                "axis": ex.get(cal_axis, "y"),
                "axis_note": ex.get(cal_note, ""),
            })
            continue
        if xf not in ex or yf not in ex:
            continue
        points.append({
            "key": it["key"],
            "label": point_label(data),
            "x": float(ex[xf]),
            "y": float(ex[yf]),
            "note": ex.get(note_f, ""),
            "marker": ex.get(marker_f, ""),
            "is_this_study": ex.get(study_f, "false") == "true",
        })
    return points, calibrators, skipped


def y_axis_title(cfg: dict, calibrators: list) -> str:
    base = cfg["axes"]["y"]["label"]
    y_cal = [c for c in calibrators if c["axis"] == "y"]
    if y_cal:
        note = y_cal[0].get("axis_note")
        suffix = f"; axis after {y_cal[0]['label']}"
        if note:
            suffix += f" ({note})"
        return f"{base}<br><sub>{suffix.strip('; ')}</sub>"
    return base


_TEXT_POS = (
    "top center", "bottom center", "middle left", "middle right",
    "top left", "top right", "bottom left", "bottom right",
)


def _visible_lines(text: str) -> list[str]:
    plain = re.sub(r"<[^>]+>", "", text)
    return [ln for ln in plain.split("<br>") if ln]


def _label_box(x: float, y: float, text: str, pos: str, xspan: float, yspan: float):
    lines = _visible_lines(text) or [""]
    w = min(3.8, max(0.7, 0.092 * max(len(ln) for ln in lines))) * (xspan / 10)
    h = (0.34 * len(lines)) * (yspan / 10)
    pad = 0.12 * (yspan / 10)
    if "left" in pos:
        x0, x1 = x - w - pad, x - pad
    elif "right" in pos:
        x0, x1 = x + pad, x + w + pad
    else:
        x0, x1 = x - w / 2, x + w / 2
    if pos.startswith("top"):
        y0, y1 = y + pad, y + h + pad
    elif pos.startswith("bottom"):
        y0, y1 = y - h - pad, y - pad
    else:
        y0, y1 = y - h / 2, y + h / 2
    return (x0, y0, x1, y1)


def _overlaps(a, b) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def assign_textpositions(points: list, labels: list, xr: list, yr: list) -> list[str]:
    xspan = max(xr[1] - xr[0], 1e-6)
    yspan = max(yr[1] - yr[0], 1e-6)
    markers = [
        (p["x"] - 0.22, p["y"] - 0.22, p["x"] + 0.22, p["y"] + 0.22)
        for p in points
    ]
    placed: list = []
    out: list[str] = []
    for i, p in enumerate(points):
        others = markers[:i] + markers[i + 1 :]
        best, best_score, best_box = _TEXT_POS[0], 10**9, None
        for pos in _TEXT_POS:
            box = _label_box(p["x"], p["y"], labels[i], pos, xspan, yspan)
            score = 10 * sum(1 for b in placed + others if _overlaps(box, b))
            if box[0] < xr[0] or box[2] > xr[1]:
                score += 4
            if box[1] < yr[0] or box[3] > yr[1]:
                score += 4
            if pos.startswith("top") and p["y"] > yr[1] - 0.9:
                score += 3
            if pos.startswith("bottom") and p["y"] < yr[0] + 0.9:
                score += 3
            if "left" in pos and p["x"] < xr[0] + 1.1:
                score += 3
            if "right" in pos and p["x"] > xr[1] - 1.1:
                score += 3
            if score < best_score:
                best, best_score, best_box = pos, score, box
        out.append(best)
        placed.append(best_box)
    return out


def _scatter(points, **kwargs):
    notes = [
        p["note"] + "<br><i>click → select in Zotero</i>" if p.get("key") else p["note"]
        for p in points
    ]
    opts = dict(
        x=[p["x"] for p in points],
        y=[p["y"] for p in points],
        customdata=[p.get("key", "") for p in points],
        mode="markers+text",
        hovertext=notes,
        hoverinfo="text",
        textfont=dict(size=11),
        cliponaxis=False,
    )
    opts.update(kwargs)
    return go.Scatter(**opts)


def build_figure(cfg: dict, points: list, calibrators: list):
    fig = go.Figure()
    ax = cfg["axes"]
    xr = ax["x"].get("range", [0, 10])
    yr = ax["y"].get("range", [0, 10])
    pf = cfg.get("points", {})
    mk = cfg.get("markers", {})
    gap_suffix = pf.get("gap_label_suffix", " (prior work)")
    study_label = pf.get("study_label", "THIS STUDY")

    gz = cfg.get("gap_zone")
    if gz:
        r = gz["rect"]
        fig.add_shape(
            type="rect", x0=r[0], y0=r[1], x1=r[2], y1=r[3],
            fillcolor=gz.get("fill", "rgba(220,50,50,0.05)"),
            line=dict(width=0), layer="below")
        if gz.get("label"):
            pos = gz.get("label_pos", [(r[0] + r[2]) / 2, r[3] - 0.7])
            fig.add_annotation(
                x=pos[0], y=pos[1], showarrow=False,
                font=dict(size=11, color="#d33"), text=gz["label"])

    ml = cfg.get("midlines")
    if ml and len(ml) >= 2:
        fig.add_hline(y=ml[1], line_dash="dot", line_color="#bbb")
        fig.add_vline(x=ml[0], line_dash="dot", line_color="#bbb")

    def display_label(p):
        if p["is_this_study"]:
            return p["label"] or study_label
        if p["marker"] == "gap_adjacent":
            head, *rest = p["label"].split("<br>", 1)
            extra = gap_suffix.strip()
            head = f"{head} {extra}" if extra else head
            return "<br>".join([head, *rest])
        return p["label"]

    labels = [display_label(p) for p in points]
    positions = assign_textpositions(points, labels, xr, yr)
    for p, lab, pos in zip(points, labels, positions):
        p["_text"] = lab
        p["_pos"] = pos

    this_study = [p for p in points if p["is_this_study"]]
    gap_adjacent = [p for p in points if p["marker"] == "gap_adjacent"]
    normal = [p for p in points if not p["is_this_study"] and p["marker"] != "gap_adjacent"]

    def mstyle(name):
        s = mk.get(name, mk.get("default", {}))
        return dict(size=s.get("size", 14), color=s.get("color", "#4472C4"))

    if normal:
        fig.add_trace(_scatter(
            normal, text=[p["_text"] for p in normal],
            textposition=[p["_pos"] for p in normal],
            marker=mstyle("default")))

    if gap_adjacent:
        fig.add_trace(_scatter(
            gap_adjacent,
            text=[p["_text"] for p in gap_adjacent],
            textposition=[p["_pos"] for p in gap_adjacent],
            marker=mstyle("gap_adjacent")))

    if this_study:
        ts = mk.get("this_study", {})
        fig.add_trace(_scatter(
            this_study,
            text=[p["_text"] for p in this_study],
            textposition=[p["_pos"] for p in this_study],
            marker=dict(
                size=ts.get("size", 28), color=ts.get("color", "crimson"),
                symbol=ts.get("symbol", "circle-open"),
                line=dict(width=3))))

    for c in calibrators:
        note = f"<br>{c['axis_note']}" if c["axis_note"] else ""
        if c["axis"] == "y":
            fig.add_annotation(
                xref="paper", yref="paper", x=-0.13, y=0.5, textangle=-90,
                showarrow=False, font=dict(size=10, color="#888"),
                text=f"axis after {c['label']}{note}")
        elif c["axis"] == "x":
            fig.add_annotation(
                xref="paper", yref="paper", x=0.5, y=1.06,
                showarrow=False, font=dict(size=10, color="#888"),
                text=f"axis after {c['label']}{note}")

    caption = cfg.get("caption", "")
    if caption:
        fig.add_annotation(
            xref="paper", yref="paper", x=0, y=-0.16, showarrow=False,
            align="left", font=dict(size=10, color="#666"), text=caption)

    fig.update_layout(
        title=dict(text=cfg.get("title", cfg["id"]), font=dict(size=22, color="#222")),
        font=dict(color="#222"),
        xaxis=dict(title=ax["x"]["label"], range=xr, title_font=dict(size=16),
                   gridcolor="#eee", linecolor="#ccc", zerolinecolor="#eee"),
        yaxis=dict(title=y_axis_title(cfg, calibrators), range=yr, title_font=dict(size=16),
                   gridcolor="#eee", linecolor="#ccc", zerolinecolor="#eee"),
        showlegend=False, autosize=True,
        margin=dict(l=100, r=40, t=90, b=130),
        paper_bgcolor="white", plot_bgcolor="white")
    return fig


def load_icon(name: str) -> str:
    return (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")


def build_ui_html(readme_js: str, port: int) -> str:
    icon_book = load_icon("book")
    icon_refresh = load_icon("refresh")
    icon_x = load_icon("x")
    icon_sun = load_icon("sun")
    icon_moon = load_icon("moon")
    return f"""
<div id="pmap-ui" class="pmap-dock">
  <button type="button" class="pmap-btn" id="pmap-btn-theme" aria-label="Theme" title="Light / Dark">
    <span class="pmap-icon-moon">{icon_moon}</span>
    <span class="pmap-icon-sun">{icon_sun}</span>
  </button>
  <button type="button" class="pmap-btn" id="pmap-btn-readme" aria-label="README" title="README">{icon_book}</button>
  <button type="button" class="pmap-btn" id="pmap-btn-update" aria-label="更新" title="从 Zotero 重新拉数据">{icon_refresh}</button>
</div>
<div id="pmap-toast" class="pmap-toast"></div>
<div id="pmap-panel" class="pmap-panel">
  <div class="pmap-sheet">
    <header class="pmap-sheet-head">
      <span class="pmap-sheet-title">{icon_book}<span>README</span></span>
      <button type="button" class="pmap-btn pmap-btn-ghost" id="pmap-btn-close" aria-label="关闭">{icon_x}</button>
    </header>
    <div id="pmap-readme" class="pmap-readme pmap-prose"></div>
  </div>
</div>
<script>
(function() {{
  const README = {readme_js};
  const PORT = {port};
  const BRIDGE = {BRIDGE_PORT};
  let opening = false;
  const toast = (msg, busy = false) => {{
    const el = document.getElementById('pmap-toast');
    el.textContent = msg;
    el.classList.toggle('busy', busy);
    el.classList.add('show');
    clearTimeout(el._t);
    if (!busy) el._t = setTimeout(() => el.classList.remove('show'), 2200);
  }};
  const pointLabel = (pt, key) => {{
    const t = pt.text ?? pt.data?.text?.[pt.pointIndex];
    const s = Array.isArray(t) ? t[0] : t;
    return (s || key || '').replace(/\\s*\\(closest prior work\\)|\\s*\\(prior work\\)$/i, '').trim();
  }};
  const openInZotero = async (key, label) => {{
    if (!key || opening) return;
    opening = true;
    document.body.classList.add('pmap-busy');
    toast('正在定位 · ' + (label || key), true);
    try {{
      const r = await fetch('http://127.0.0.1:' + BRIDGE + '/select/' + key);
      if (!r.ok) throw new Error('bridge');
      const j = await r.json();
      if (!j.ok) {{
        toast('定位失败 · ' + (j.error || label || key));
        return;
      }}
      toast('已在 Zotero 中选中 · ' + (label || key));
    }} catch (_) {{
      toast('请先启用 Domain Expansion 插件并保持 Zotero 运行');
    }} finally {{
      opening = false;
      document.body.classList.remove('pmap-busy');
    }}
  }};
  const panel = document.getElementById('pmap-panel');
  const readmeEl = document.getElementById('pmap-readme');
  readmeEl.innerHTML = marked.parse(README);
  document.getElementById('pmap-btn-readme').onclick = () => panel.classList.add('open');
  document.getElementById('pmap-btn-close').onclick = () => panel.classList.remove('open');
  panel.onclick = (e) => {{ if (e.target === panel) panel.classList.remove('open'); }};
  (function bindPlot() {{
    const gd = document.querySelector('.plotly-graph-div');
    if (!gd || typeof gd.on !== 'function') return setTimeout(bindPlot, 120);
    gd.on('plotly_click', (ev) => {{
      const pt = ev.points && ev.points[0];
      if (!pt) return;
      const key = pt.customdata || pt.data?.customdata?.[pt.pointIndex];
      openInZotero(key, pointLabel(pt, key));
    }});
  }})();
  document.getElementById('pmap-btn-update').onclick = async () => {{
    const btn = document.getElementById('pmap-btn-update');
    btn.disabled = true; btn.classList.add('is-loading'); toast('更新中…');
    const urls = [
      location.protocol.startsWith('http') ? '/update' : null,
      'http://127.0.0.1:' + PORT + '/update',
    ].filter(Boolean);
    let ok = false, detail = '';
    for (const url of urls) {{
      try {{
        const r = await fetch(url, {{ method: 'POST' }});
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const j = await r.json().catch(() => ({{}}));
        detail = j.msg || 'ok';
        ok = true; break;
      }} catch (e) {{ detail = String(e.message || e); }}
    }}
    btn.disabled = false; btn.classList.remove('is-loading');
    if (ok) {{
      toast('已更新 · ' + detail);
      setTimeout(() => location.reload(), 500);
    }} else {{
      toast('需先启动服务: python generate.py --config <map.yaml> --serve');
    }}
  }};
  const THEMES = {{
    light: {{ paper:'#fff', plot:'#fff', font:'#222', grid:'#eee', axis:'#ccc', mid:'#bbb', muted:'#888', caption:'#666', gapFill:'rgba(220,50,50,0.05)', gapText:'#d33' }},
    dark: {{ paper:'#121212', plot:'#121212', font:'#e8e8e8', grid:'#2a2a2a', axis:'#444', mid:'#555', muted:'#999', caption:'#aaa', gapFill:'rgba(220,50,50,0.14)', gapText:'#f66' }},
  }};
  const applyTheme = (name) => {{
    document.documentElement.setAttribute('data-theme', name);
    try {{ localStorage.setItem('de-theme', name); }} catch (_) {{}}
    const gd = document.querySelector('.plotly-graph-div');
    const t = THEMES[name];
    if (!gd || !window.Plotly) return;
    const shapes = (gd.layout.shapes || []).map((s) => {{
      const c = Object.assign({{}}, s);
      if (s.type === 'rect') c.fillcolor = t.gapFill;
      if (s.line && s.type !== 'rect') c.line = Object.assign({{}}, s.line, {{ color: t.mid }});
      return c;
    }});
    const anns = (gd.layout.annotations || []).map((a) => {{
      const col = (a.font && a.font.color) || '';
      const next = (col === '#d33' || col === '#f66') ? t.gapText
        : (col === '#666' || col === '#aaa') ? t.caption : t.muted;
      return Object.assign({{}}, a, {{ font: Object.assign({{}}, a.font, {{ color: next }}) }});
    }});
    Plotly.relayout(gd, {{
      paper_bgcolor: t.paper, plot_bgcolor: t.plot, 'font.color': t.font,
      'title.font.color': t.font,
      'xaxis.gridcolor': t.grid, 'yaxis.gridcolor': t.grid,
      'xaxis.linecolor': t.axis, 'yaxis.linecolor': t.axis,
      'xaxis.zerolinecolor': t.grid, 'yaxis.zerolinecolor': t.grid,
      'xaxis.tickfont.color': t.font, 'yaxis.tickfont.color': t.font,
      'xaxis.title.font.color': t.font, 'yaxis.title.font.color': t.font,
      shapes, annotations: anns,
    }});
    Plotly.restyle(gd, {{ 'textfont.color': t.font }});
  }};
  const saved = (() => {{ try {{ return localStorage.getItem('de-theme'); }} catch (_) {{ return null; }} }})() || 'light';
  const waitPlot = () => {{
    const gd = document.querySelector('.plotly-graph-div');
    if (!gd || !window.Plotly) return setTimeout(waitPlot, 80);
    applyTheme(saved);
  }};
  waitPlot();
  document.getElementById('pmap-btn-theme').onclick = () => {{
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    applyTheme(cur === 'dark' ? 'light' : 'dark');
  }};
}})();
</script>
"""


_UI_CSS = """<style>
:root {
  --pmap-page: #fff;
  --pmap-fg: #5a5a5a;
  --pmap-fg-hover: #1a1a1a;
  --pmap-bg: rgba(255,255,255,.72);
  --pmap-border: rgba(0,0,0,.08);
  --pmap-shadow: 0 2px 12px rgba(0,0,0,.06);
  --pmap-blur: blur(10px);
  --pmap-sheet: rgba(250,250,250,.96);
  --pmap-prose: #333;
  --pmap-head: #111;
}
[data-theme="dark"] {
  --pmap-page: #121212;
  --pmap-fg: #c8c8c8;
  --pmap-fg-hover: #fff;
  --pmap-bg: rgba(28,28,28,.78);
  --pmap-border: rgba(255,255,255,.12);
  --pmap-shadow: 0 2px 12px rgba(0,0,0,.45);
  --pmap-sheet: rgba(22,22,22,.96);
  --pmap-prose: #ccc;
  --pmap-head: #eee;
}
html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; background: var(--pmap-page); }
.plotly-graph-div { width: 100vw !important; height: 100vh !important; }
.pmap-dock {
  position: fixed; right: 14px; bottom: 14px; z-index: 9999;
  display: flex; gap: 4px; padding: 4px;
  background: var(--pmap-bg); border: 1px solid var(--pmap-border);
  border-radius: 999px; box-shadow: var(--pmap-shadow);
  backdrop-filter: var(--pmap-blur); -webkit-backdrop-filter: var(--pmap-blur);
  opacity: .18; transition: opacity .25s ease;
}
.pmap-dock:hover, .pmap-dock:focus-within { opacity: .78; }
.pmap-btn {
  display: grid; place-items: center;
  width: 32px; height: 32px; padding: 0;
  border: 0; border-radius: 999px; cursor: pointer;
  color: var(--pmap-fg); background: transparent;
  transition: color .15s, background .15s;
}
.pmap-btn svg { width: 16px; height: 16px; display: block; }
.pmap-btn:hover { color: var(--pmap-fg-hover); background: rgba(127,127,127,.12); }
.pmap-icon-sun { display: none; }
[data-theme="dark"] .pmap-icon-sun { display: block; }
[data-theme="dark"] .pmap-icon-moon { display: none; }
.pmap-btn:disabled { opacity: .45; cursor: wait; }
.pmap-btn.is-loading svg { animation: pmap-spin .75s linear infinite; }
@keyframes pmap-spin { to { transform: rotate(360deg); } }
.pmap-toast {
  position: fixed; left: 50%; bottom: 22px; transform: translateX(-50%) translateY(8px);
  z-index: 10000; pointer-events: none;
  background: rgba(28,28,28,.88); color: #f0f0f0;
  font: 12px/1.4 system-ui, sans-serif;
  padding: 8px 14px; border-radius: 8px; max-width: 80vw;
  opacity: 0; transition: opacity .2s, transform .2s;
}
.pmap-toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
.pmap-toast.busy::before {
  content: ''; display: inline-block; width: 10px; height: 10px; margin-right: 8px;
  border: 2px solid rgba(255,255,255,.25); border-top-color: #fff; border-radius: 50%;
  animation: pmap-spin .65s linear infinite; vertical-align: -1px;
}
body.pmap-busy { cursor: wait; }
body.pmap-busy .plotly-graph-div { opacity: .94; transition: opacity .12s ease; }
.pmap-panel {
  display: none; position: fixed; inset: 0; z-index: 10001;
  background: rgba(0,0,0,.22); backdrop-filter: blur(2px);
}
.pmap-panel.open { display: block; }
.pmap-sheet {
  position: absolute; right: 0; top: 0; bottom: 0; width: min(420px, 92vw);
  background: var(--pmap-sheet); box-shadow: -4px 0 24px rgba(0,0,0,.1);
  display: flex; flex-direction: column;
}
.pmap-sheet-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 14px 14px 10px 18px; border-bottom: 1px solid var(--pmap-border);
}
.pmap-sheet-title {
  display: flex; align-items: center; gap: 8px;
  font: 600 13px system-ui, sans-serif; color: var(--pmap-head);
}
.pmap-sheet-title svg { width: 16px; height: 16px; color: var(--pmap-fg); }
.pmap-btn-ghost { width: 28px; height: 28px; }
.pmap-readme {
  flex: 1; margin: 0; padding: 16px 20px 28px; overflow: auto;
}
.pmap-prose { font: 13px/1.6 system-ui, sans-serif; color: var(--pmap-prose); }
.pmap-prose h1 { font-size: 1.35em; margin: 0 0 .6em; color: var(--pmap-head); }
.pmap-prose h2 { font-size: 1.1em; margin: 1.4em 0 .5em; color: var(--pmap-head);
  padding-bottom: .25em; border-bottom: 1px solid var(--pmap-border); }
.pmap-prose h3 { font-size: .95em; margin: 1.1em 0 .4em; color: var(--pmap-head); }
.pmap-prose p, .pmap-prose ul, .pmap-prose ol { margin: .5em 0; }
.pmap-prose ul, .pmap-prose ol { padding-left: 1.3em; }
.pmap-prose li { margin: .25em 0; }
.pmap-prose code { font: .9em ui-monospace, Consolas, monospace;
  background: rgba(0,0,0,.05); padding: .1em .35em; border-radius: 4px; }
.pmap-prose pre { background: rgba(127,127,127,.08); border: 1px solid var(--pmap-border);
  border-radius: 6px; padding: 10px 12px; overflow-x: auto; margin: .6em 0; }
.pmap-prose pre code { background: none; padding: 0; font-size: .85em; }
.pmap-prose table { border-collapse: collapse; width: 100%; margin: .8em 0; font-size: .92em; }
.pmap-prose th, .pmap-prose td { border: 1px solid var(--pmap-border); padding: 6px 8px; text-align: left; }
.pmap-prose th { background: rgba(0,0,0,.03); font-weight: 600; }
.pmap-prose hr { border: 0; border-top: 1px solid var(--pmap-border); margin: 1.2em 0; }
.pmap-prose strong { font-weight: 600; color: var(--pmap-head); }
.pmap-prose a { color: #2563eb; text-decoration: none; }
.pmap-prose a:hover { text-decoration: underline; }
</style>"""


def write_fullscreen_html(fig, path: Path, cfg: dict):
    readme_path = resolve_readme(cfg)
    readme_raw = readme_path.read_text(encoding="utf-8") if readme_path else "(no readme configured)"
    readme_js = json.dumps(readme_raw)
    marked_js = (UI_DIR / "marked.min.js").read_text(encoding="utf-8")
    port = cfg.get("port", 8765)
    page = fig.to_html(full_html=True, include_plotlyjs=True, config={"responsive": True})
    ui = build_ui_html(readme_js, port)
    boot = "<script>(function(){try{var t=localStorage.getItem('de-theme')||'light';document.documentElement.setAttribute('data-theme',t);}catch(e){}})();</script>"
    head = _UI_CSS + boot + f"\n<script>{marked_js}</script>\n"
    page = page.replace("</head>", head + "</head>", 1)
    if "</body>" in page:
        page = page.replace("</body>", ui + "\n</body>", 1)
    else:
        page += ui
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")


def setup_env(cfg: dict, env_file: Path | None):
    if env_file and env_file.exists():
        load_dotenv(env_file)
    load_dotenv(DIR / ".env")
    if cfg.get("env_file"):
        p = Path(cfg["env_file"])
        if not p.is_absolute():
            p = cfg["_dir"] / p
        if p.exists():
            load_dotenv(p)


def regenerate(map_path: Path) -> str:
    global ACTIVE_CFG
    cfg = load_map_config(map_path)
    ACTIVE_CFG = cfg
    if not cfg.get("demo"):
        env = os.environ.get("DOMAIN_EXPANSION_ENV")
        setup_env(cfg, Path(env) if env else None)
    out = resolve_output(cfg)
    points, calibrators, skipped = load_items(cfg)
    fig = build_figure(cfg, points, calibrators)
    write_fullscreen_html(fig, out, cfg)
    n_study = sum(1 for p in points if p["is_this_study"])
    n_adj = sum(1 for p in points if p["marker"] == "gap_adjacent")
    n_normal = len(points) - n_study - n_adj
    msg = (f"{n_normal} normal · {n_adj} gap-adjacent · {n_study} this-study · "
           f"{len(calibrators)} calibrators · {len(skipped)} skipped")
    print(f"done: {msg} -> {out}")
    return msg


def serve(map_path: Path, open_browser: bool = True):
    global ACTIVE_MAP
    ACTIVE_MAP = map_path.resolve()
    cfg = load_map_config(ACTIVE_MAP)
    setup_env(cfg, None)
    if cfg.get("env_file"):
        p = Path(cfg["env_file"])
        if not p.is_absolute():
            p = (Path(os.environ.get("DOMAIN_EXPANSION_ROOT", cfg["_dir"].parent.parent))
                 / cfg["env_file"]).resolve()
        if p.exists():
            load_dotenv(p)
    port = cfg.get("port", 8765)
    regenerate(ACTIVE_MAP)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            print(f"[serve] {args[0]}")

        def _json(self, code: int, payload: dict):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(raw)

        def _file(self, path: Path):
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.end_headers()

        def do_GET(self):
            p = urlparse(self.path).path
            out = resolve_output(load_map_config(ACTIVE_MAP))
            if p in ("/", "/index.html", f"/{out.name}"):
                self._file(out)
            else:
                self.send_error(404)

        def do_POST(self):
            p = urlparse(self.path).path
            if p == "/update":
                try:
                    msg = regenerate(ACTIVE_MAP)
                    self._json(200, {"ok": True, "msg": msg})
                except Exception as e:
                    self._json(500, {"ok": False, "msg": str(e)})
            else:
                self.send_error(404)

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"serving {url}  [{cfg['id']}]")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    httpd.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Domain Expansion map generator")
    ap.add_argument("--config", type=Path, required=True, help="map yaml 路径")
    ap.add_argument("--serve", action="store_true", help="本地服务 + 页面内一键更新")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--env-file", type=Path, help="覆盖 .env 路径")
    args = ap.parse_args()
    if args.env_file:
        os.environ["DOMAIN_EXPANSION_ENV"] = str(args.env_file)
    if args.serve:
        serve(args.config, open_browser=not args.no_browser)
    else:
        if args.env_file:
            load_dotenv(args.env_file)
        regenerate(args.config)
