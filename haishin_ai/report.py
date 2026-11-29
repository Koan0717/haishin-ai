"""分析結果を HTML レポートにする（ブラウザで開くだけで見られる）"""
from __future__ import annotations

import html
from pathlib import Path

from .utils import fmt_time

CSS = """
:root{--bg:#f7f7f8;--card:#fff;--fg:#1d1d1f;--muted:#6b6b76;--line:#e3e3e8;--accent:#6d4aff;
--hi:#d93b3b;--mid:#d9822b;--lo:#3b8bd9;--bar:#6d4aff;--bar2:#18a999}
@media (prefers-color-scheme:dark){:root{--bg:#141418;--card:#1e1e24;--fg:#ececf1;--muted:#a0a0ad;
--line:#33333d;--accent:#a08cff;--bar:#a08cff;--bar2:#3fd4b9}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font-family:"Hiragino Sans","Yu Gothic UI","Meiryo",system-ui,sans-serif;line-height:1.7}
main{max-width:960px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:1.5rem;margin:.2em 0}h2{font-size:1.15rem;margin:0 0 .6em;border-left:4px solid var(--accent);padding-left:.5em}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:16px 0}
.muted{color:var(--muted)}.score{font-size:2.6rem;font-weight:700;color:var(--accent)}
table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:.85rem}.t{width:1%;font-family:ui-monospace,Consolas,monospace;white-space:nowrap}
.p{display:inline-block;border-radius:6px;padding:0 8px;color:#fff;font-size:.8rem}
.p-高{background:var(--hi)}.p-中{background:var(--mid)}.p-低{background:var(--lo)}
ul{padding-left:1.2em}pre{white-space:pre-wrap;background:var(--bg);padding:12px;border-radius:8px}
.tabs a{margin-right:12px}svg{width:100%;height:auto}
"""


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _chart(rows: list[dict]) -> str:
    """1分ごとのコメント数（棒）と発話率（線）"""
    if not rows:
        return ""
    n, w, h = len(rows), 900, 160
    bw = w / n
    mx = max(1, max(r["chat_count"] for r in rows))
    bars = "".join(
        f'<rect x="{i * bw:.1f}" y="{h - r["chat_count"] / mx * (h - 10):.1f}" width="{max(1, bw - 1):.1f}" '
        f'height="{r["chat_count"] / mx * (h - 10):.1f}" fill="var(--bar)" opacity=".75">'
        f'<title>{fmt_time(r["start"])} コメ{r["chat_count"]}件 発話{r["speech_ratio"]:.0%}</title></rect>'
        for i, r in enumerate(rows))
    pts = " ".join(f"{(i + .5) * bw:.1f},{h - r['speech_ratio'] * (h - 10):.1f}" for i, r in enumerate(rows))
    ticks = "".join(f'<text x="{i * bw:.0f}" y="{h + 14}" font-size="11" fill="var(--muted)">'
                    f'{fmt_time(rows[i]["start"])}</text>' for i in range(0, n, max(1, n // 8)))
    return (f'<svg viewBox="0 0 {w} {h + 20}" role="img" aria-label="コメント数と発話率">{bars}'
            f'<polyline points="{pts}" fill="none" stroke="var(--bar2)" stroke-width="2"/>{ticks}</svg>'
            '<p class="muted">棒＝1分ごとのコメント数　線＝しゃべっている割合（低い所は離脱されやすい）</p>')


def _one(name: str, a: dict) -> str:
    imp = "".join(
        f'<tr><td class="t">{_e(i["time"])}</td><td><span class="p p-{_e(i["priority"])}">{_e(i["priority"])}</span></td>'
        f'<td><b>{_e(i["issue"])}</b><br>{_e(i["suggestion"])}</td></tr>' for i in a.get("improvements", []))
    risks = "".join(f'<tr><td class="t">{_e(r["start"])}〜{_e(r["end"])}</td><td>{_e(r["reason"])}</td></tr>'
                    for r in a.get("retention_risks", []))
    cuts = "".join(f'<tr><td class="t">{_e(c["start"])}〜{_e(c["end"])}</td><td><span class="p p-{_e(c["confidence"])}">'
                   f'{_e(c["confidence"])}</span></td><td>{_e(c["reason"])}</td></tr>' for c in a.get("cuts", []))
    hl = "".join(f'<tr><td class="t">{_e(x["start"])}〜{_e(x["end"])}</td><td><b>{_e(x["title"])}</b><br>{_e(x["reason"])}</td></tr>'
                 for x in a.get("highlights", []))
    lst = lambda xs: "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in xs) + "</ul>" if xs else '<p class="muted">なし</p>'
    chap = "\n".join(f'{c["time"]} {c["title"]}' for c in a.get("chapters", []))
    return f"""
<section id="{_e(name)}">
<div class="card"><h2>総評（{_e(name)}）</h2><div class="score">{_e(a.get("overall_score"))}<span class="muted" style="font-size:1rem"> / 100</span></div>
<p>{_e(a.get("summary"))}</p><h3>良い点</h3>{lst(a.get("good_points", []))}</div>
<div class="card"><h2>改善点</h2><table><tr><th>時刻</th><th>優先度</th><th>内容</th></tr>{imp}</table></div>
<div class="card"><h2>離脱しやすい区間</h2><table>{risks or '<tr><td class="muted">なし</td></tr>'}</table></div>
<div class="card"><h2>カット案</h2><table><tr><th>区間</th><th>確信度</th><th>理由</th></tr>{cuts}</table></div>
<div class="card"><h2>見どころ（切り抜き候補）</h2><table>{hl or '<tr><td class="muted">なし</td></tr>'}</table></div>
<div class="card"><h2>タイトル案</h2>{lst(a.get("title_ideas", []))}<h2>サムネ案</h2>{lst(a.get("thumbnail_ideas", []))}</div>
<div class="card"><h2>概要欄の案</h2><pre>{_e(a.get("description"))}\n\n{_e(chap)}</pre></div>
<div class="card"><h2>次の配信で試すこと</h2>{lst(a.get("next_stream_tips", []))}</div>
</section>"""


def write_report(path: Path, meta: dict, analyses: dict[str, dict], rows: list[dict],
                 edit_summary: str = "") -> Path:
    tabs = "".join(f'<a href="#{_e(n)}">{_e(n)}</a>' for n in analyses) if len(analyses) > 1 else ""
    body = "".join(_one(n, a) for n, a in analyses.items())
    dur = meta.get("local_duration") or meta.get("duration") or 0
    path.write_text(f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>配信分析レポート</title><style>{CSS}</style></head>
<body><main><p class="muted">配信分析レポート</p><h1>{_e(meta.get("title"))}</h1>
<p class="muted">{_e(meta.get("channel") or meta.get("uploader"))}　長さ {fmt_time(dur)}　再生 {_e(meta.get("view_count") or "-")}　
<a href="{_e(meta.get("source"))}">元の動画</a></p>
{f'<p class="tabs">AIごとの結果: {tabs}</p>' if tabs else ''}
<div class="card"><h2>盛り上がりの流れ</h2>{_chart(rows)}</div>
{f'<div class="card"><h2>編集結果</h2><pre>{_e(edit_summary)}</pre></div>' if edit_summary else ''}
{body}</main></body></html>""", encoding="utf-8")
    return path
