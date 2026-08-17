# Domain Expansion

Zotero **positioning map**: a collection becomes an interactive 2D map. Click a point to select that item in Zotero.

把 Zotero 分类做成交互四象限定位图。点击散点 → 在 Zotero 里选中对应文献。

> Personal research maps stay on your machine. Do not commit your own `maps/*.yaml` or `.env`.
> 个人课题配置只放本机，不要把你的 map yaml 或 API key 推到 GitHub。

---

## Install / 安装

1. Clone this repo / 克隆本仓库
2. `pip install -r engine/requirements.txt`
3. Copy `.env.example` → `.env`, fill `ZOTERO_API_KEY` and `ZOTERO_LIBRARY_ID`
4. `powershell -ExecutionPolicy Bypass -File install.ps1`  
   → writes `~/Zotero/domain-expansion/config.yaml`
5. `powershell -ExecutionPolicy Bypass -File pack-xpi.ps1`
6. Zotero: Tools → Add-ons → Install Add-on From File → `domain-expansion.xpi` → restart

Toolbar **Domain Expansion** → pick a map.

---

## Preview the example (no Zotero) / 预览示例（不连库）

```powershell
python engine/generate.py --config maps/example.yaml --serve
```

Placeholder papers: **Paper A / B / C / D**, **This Study**.  
Axes: **Axis X**, **Axis Y**. Bottom-right: ☀ / ☽ light·dark.

截图请用这张 example，不要用你自己的课题图。

---

## New map / 新建一张图

1. Copy `maps/example.yaml` → `maps/my-review.yaml`
2. Set `demo: false` (or delete it), then `collection_key` or `collection_name`
3. Edit `axes.x/y.label` and `axes.x/y.field`
4. In Zotero Extra:

```
de.x: 3
de.y: 7
de.note: one-line note
```

| Extra | Meaning |
|---|---|
| `de.x` / `de.y` | coordinates |
| `de.note` | hover text |
| `de.marker: gap_adjacent` | closest prior work |
| `de.is_study: true` | your study |
| `role: axis_calibrator` | axis source paper (not a point) |

Multiple reviews = multiple yaml files + multiple collections.

Keep private maps **gitignored** (see `.gitignore`) or outside the repo, e.g. `~/Zotero/domain-expansion/maps/`.

---

## Layout

```
plugin/     Zotero add-on (bridge + toolbar)
engine/     Plotly generator
maps/       public example only
```

---

MIT
