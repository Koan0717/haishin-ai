"""AI に渡す「1分ごとのタイムライン」を作る"""
from __future__ import annotations

from .signals import silences
from .utils import fmt_time


def build_timeline(duration: float, transcript: list[dict], levels: list[float],
                   chat: list[dict], *, bucket: int = 60) -> tuple[str, list[dict]]:
    n = max(1, int(duration // bucket) + (1 if duration % bucket else 0))
    rows = [{"start": i * bucket, "end": min(duration, (i + 1) * bucket), "text": [], "chat": [],
             "db": [], "speech": 0.0} for i in range(n)]
    for seg in transcript:
        i = min(n - 1, int(seg["start"] // bucket))
        rows[i]["text"].append(seg["text"])
        rows[i]["speech"] += max(0.0, seg["end"] - seg["start"])
    for m in chat:
        i = int(m["t"] // bucket)
        if 0 <= i < n:
            rows[i]["chat"].append(m)
    for sec, db in enumerate(levels):
        i = min(n - 1, sec // bucket)
        rows[i]["db"].append(db)

    avg_chat = (len(chat) / n) if chat else 0
    lines = []
    for r in rows:
        length = max(1.0, r["end"] - r["start"])
        loud = [d for d in r["db"] if d > -100]
        db = sum(loud) / len(loud) if loud else -120
        quiet = sum(1 for d in r["db"] if d < -45) / max(1, len(r["db"]))
        r.update(avg_db=round(db, 1), silent_ratio=round(quiet, 2),
                 speech_ratio=round(min(1.0, r["speech"] / length), 2), chat_count=len(r["chat"]))
        mark = ""
        if avg_chat and len(r["chat"]) >= avg_chat * 2 and len(r["chat"]) >= 5:
            mark = " ★コメント急増"
        sample = " / ".join(m["text"][:40] for m in r["chat"][:: max(1, len(r["chat"]) // 4)][:4])
        lines.append(
            f"[{fmt_time(r['start'])}-{fmt_time(r['end'])}] 音量{db:.0f}dB 無音{quiet:.0%} "
            f"発話{r['speech_ratio']:.0%} コメ{len(r['chat'])}件{mark}\n"
            f"  話: {' '.join(r['text']) or '（発話なし）'}\n"
            + (f"  コメ例: {sample}\n" if sample else "")
        )
    return "\n".join(lines), rows


def silence_summary(levels: list[float], *, min_len: float = 20.0) -> str:
    sil = silences(levels, min_len=min_len)
    if not sil:
        return "（20秒以上の無音区間はありません）"
    return "\n".join(f"- {fmt_time(a)}〜{fmt_time(b)}（{int(b - a)}秒）" for a, b in sil[:80])
