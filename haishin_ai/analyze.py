"""④ AI 分析：伸びる／伸びない理由、改善点、カットすべき区間、チャプターなどを出す"""
from __future__ import annotations

from .config import Settings
from .llm import PROVIDERS, available_providers, generate_json
from .signals import silences
from .utils import ToolError, fmt_time, write_json

_range = {"type": "object", "additionalProperties": False,
          "required": ["start", "end", "reason"],
          "properties": {"start": {"type": "string", "description": "H:MM:SS"},
                         "end": {"type": "string", "description": "H:MM:SS"},
                         "reason": {"type": "string"}}}
_level = {"type": "string", "enum": ["高", "中", "低"]}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "overall_score", "good_points", "improvements", "retention_risks",
                 "cuts", "chapters", "highlights", "title_ideas", "thumbnail_ideas",
                 "description", "next_stream_tips"],
    "properties": {
        "summary": {"type": "string", "description": "配信全体の総評（伸びる／伸びない理由を含む）"},
        "overall_score": {"type": "integer", "description": "アーカイブとしての完成度 0〜100"},
        "good_points": {"type": "array", "items": {"type": "string"}},
        "improvements": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["time", "priority", "issue", "suggestion"],
            "properties": {"time": {"type": "string", "description": "H:MM:SS。全体の話なら空文字"},
                           "priority": _level, "issue": {"type": "string"},
                           "suggestion": {"type": "string"}}}},
        "retention_risks": {"type": "array", "items": _range,
                            "description": "視聴者が離脱しやすい区間"},
        "cuts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["start", "end", "reason", "confidence"],
            "properties": {"start": {"type": "string"}, "end": {"type": "string"},
                           "reason": {"type": "string"}, "confidence": _level}},
            "description": "アーカイブから削除すべき区間"},
        "chapters": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["time", "title"],
            "properties": {"time": {"type": "string"}, "title": {"type": "string"}}}},
        "highlights": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["start", "end", "title", "reason"],
            "properties": {"start": {"type": "string"}, "end": {"type": "string"},
                           "title": {"type": "string"}, "reason": {"type": "string"}}}},
        "title_ideas": {"type": "array", "items": {"type": "string"}},
        "thumbnail_ideas": {"type": "array", "items": {"type": "string"}},
        "description": {"type": "string", "description": "概要欄の文章案（チャプター以外）"},
        "next_stream_tips": {"type": "array", "items": {"type": "string"}},
    },
}

SYSTEM = """あなたはYouTube・Twitchの配信アーカイブを専門に分析するプロデューサー兼編集者です。
配信者本人から依頼を受け、アーカイブを「後から見る人が最後まで見たくなる動画」に改善します。

方針:
- 褒めるだけ・一般論だけは禁止。必ずタイムスタンプと根拠（音量・無音・発話量・コメント数・発言内容・画面）を示す。
- 「伸びない理由」ははっきり言う。ただし配信者が次に何をすればいいか、具体的な行動で示す。
- カット（cuts）はアーカイブの価値を下げる区間だけ: 開始前の待機画面、離席・休憩、長い無音、
  機材・回線トラブル、ロード待ちが続くだけの区間、同じ説明の繰り返しなど。
  盛り上がり（コメント急増）や視聴者とのやり取りは切らない。迷うものは confidence を「低」にする。
- 時刻は必ず H:MM:SS 形式で、動画の長さの範囲内で書く。
- チャプターは 0:00:00 から始め、話題や展開の変わり目で区切る（YouTube の仕様に合わせ各10秒以上）。
- 出力は日本語。"""


def build_prompt(meta: dict, timeline: str, silence_text: str, chat_total: int) -> str:
    dur = meta.get("local_duration") or meta.get("duration") or 0
    stats = {
        "タイトル": meta.get("title"), "チャンネル": meta.get("channel") or meta.get("uploader"),
        "サイト": meta.get("extractor_key"), "長さ": fmt_time(dur),
        "再生数": meta.get("view_count"), "高評価": meta.get("like_count"),
        "コメント数(動画)": meta.get("comment_count"), "登録者/フォロワー": meta.get("channel_follower_count"),
        "公開日": meta.get("upload_date"), "タグ": meta.get("tags"),
        "チャット総数": chat_total,
    }
    stats_text = "\n".join(f"- {k}: {v}" for k, v in stats.items() if v not in (None, "", []))
    desc = (meta.get("description") or "")[:1500]
    return f"""# 分析対象のアーカイブ
{stats_text}

## 現在の概要欄
{desc or '（なし）'}

## 20秒以上の無音区間
{silence_text}

## 1分ごとのタイムライン（音量・無音率・発話率・コメント数・発言・コメント例）
{timeline}

# 依頼
このアーカイブを分析し、指定された JSON 形式で答えてください。
1. 総評と点数、良い点
2. 改善点（優先度つき、どの時刻で何が問題で、どう直すか）
3. 離脱しやすい区間
4. アーカイブから削除すべき区間（cuts）
5. チャプター、見どころ、タイトル案、サムネ案、概要欄の文章
6. 次の配信で試すこと"""


def offline_analysis(meta: dict, levels: list[float], rows: list[dict]) -> dict:
    """AI を使わない簡易分析（API キーが無い時・動作確認用）"""
    dur = meta.get("local_duration") or len(levels)
    cuts = [{"start": fmt_time(a + 1), "end": fmt_time(b - 1), "reason": f"{int(b - a)}秒の無音",
             "confidence": "中"} for a, b in silences(levels, min_len=20)]
    step = 600 if dur > 1800 else max(60, int(dur // 4 // 60 * 60) or 60)
    chapters = [{"time": fmt_time(t), "title": f"パート{i + 1}"}
                for i, t in enumerate(range(0, int(dur), step))]
    hot = sorted(rows, key=lambda r: r["chat_count"], reverse=True)[:5]
    highlights = [{"start": fmt_time(r["start"]), "end": fmt_time(r["end"]),
                   "title": "コメントが多かった場面", "reason": f"コメント{r['chat_count']}件"}
                  for r in hot if r["chat_count"]]
    return {
        "summary": "（簡易分析）AI を使わず、無音とコメント数だけで判定した結果です。",
        "overall_score": 0, "good_points": [], "improvements": [], "retention_risks": [],
        "cuts": cuts, "chapters": chapters, "highlights": highlights,
        "title_ideas": [], "thumbnail_ideas": [], "description": "", "next_stream_tips": [],
    }


def analyze(settings: Settings, provider: str, meta: dict, prompt: str, frames: list[dict],
            job, *, offline_inputs=None, log=print) -> dict[str, dict]:
    """戻り値: {provider: 分析結果}。provider="all" なら使える AI 全部で分析"""
    if provider == "offline":
        result = offline_analysis(meta, *offline_inputs)
        write_json(job / "analysis_offline.json", result)
        return {"offline": result}

    targets = list(PROVIDERS) if provider == "all" else [provider]
    if provider == "all":
        keys = available_providers()
        targets = [p for p in targets if p in keys]
        if not targets:
            raise ToolError("API キーが1つも設定されていません（.env を確認してください）")
    results: dict[str, dict] = {}
    errors = []
    for p in targets:
        log(f"  {p} で分析中...（数分かかることがあります）")
        try:
            res = generate_json(settings, p, SYSTEM, prompt, SCHEMA, frames, log=log)
        except ToolError as e:
            if provider != "all":
                raise
            errors.append(f"{p}: {e}")
            log(f"  {p} は失敗しました: {e}")
            continue
        write_json(job / f"analysis_{p}.json", res)
        results[p] = res
    if not results:
        raise ToolError("どの AI でも分析できませんでした:\n" + "\n".join(errors))
    return results
