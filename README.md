# Domain Expansion

Zotero collection → interactive 2D positioning map. Click a point to select that item in Zotero.  
把 Zotero 分类做成交互定位图；点击散点即可选中文献。

![Example Map](screenshot.png)

> Keep personal maps and `.env` on your machine — do not push them.  
> 个人课题配置与 API key 只放本机，勿提交。

## Install / 安装

1. `pip install -r engine/requirements.txt`
2. `.env.example` → `.env`（填 API key）
3. `install.ps1` → `pack-xpi.ps1` → Zotero 安装 xpi 并重启
4. 工具栏 **Domain Expansion** → 选 map

预览示例（不连库）：

```powershell
python engine/generate.py --config maps/example.yaml --serve
```

右下角 ☀ / ☽ 切换浅色 / 深色。

## New map / 新建

复制 `maps/example.yaml`，改轴标题与 `collection_key`，关掉 `demo`。条目 Extra：

```
de.x: 3
de.y: 7
de.note: one-line note
```

| Extra | 含义 |
|---|---|
| `de.x` / `de.y` | 坐标 |
| `de.marker: gap_adjacent` | 邻接对标 |
| `de.is_study: true` | 本研究 |
| `role: axis_calibrator` | 轴来源（不画点） |

## Layout

`plugin/` 插件 · `engine/` 生成器 · `maps/` 公开示例

MIT
