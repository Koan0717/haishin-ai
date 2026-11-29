"""⑤ 編集プラン：AI のカット案を整理して「残す区間」を計算する。
plan.json は手で書き換えてから編集し直せる（enabled を false にすればそのカットは無効）"""
from __future__ import annotations

from bisect import bisect_right

from .signals import silences
from .utils import fmt_time, parse_time

CONF_ORDER = {"高": 3, "中": 2, "低": 1}


def make_plan(analysis: dict, duration: float, levels: list[float], *, min_confidence: str = "中",
              silence_cut: float = 0.0, provider: str = "") -> dict:
    need = CONF_ORDER.get(min_confidence, 2)
    cuts = []
    for c in analysis.get("cuts", []):
        try:
            a, b = parse_time(c["start"]), parse_time(c["end"])
        except (ValueError, KeyError):
            continue
        cuts.append({"start": fmt_time(a), "end": fmt_time(b), "reason": c.get("reason", ""),
                     "by": provider or "ai", "confidence": c.get("confidence", "中"),
                     "enabled": CONF_ORDER.get(c.get("confidence", "中"), 2) >= need})
    if silence_cut > 0:
        for a, b in silences(levels, min_len=silence_cut):
            # 前後 0.5 秒ずつは残して、切れ目が不自然にならないようにする
            cuts.append({"start": fmt_time(a + 0.5), "end": fmt_time(b - 0.5),
                         "reason": f"{int(b - a)}秒の無音", "by": "auto",
                         "confidence": "高", "enabled": True})
    return {
        "duration": duration,
        "cuts": sorted(cuts, key=lambda c: parse_time(c["start"])),
        "chapters": analysis.get("chapters", []),
        "highlights": analysis.get("highlights", []),
        "subtitles": True,
        "loudnorm": True,
    }


def keep_segments(plan: dict, *, min_keep: float = 1.0) -> list[tuple[float, float]]:
    duration = float(plan["duration"])
    spans = []
    for c in plan.get("cuts", []):
        if not c.get("enabled", True):
            continue
        a = max(0.0, parse_time(c["start"]))
        b = min(duration, parse_time(c["end"]))
        if b - a >= 1.0:
            spans.append((a, b))
    spans.sort()
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 0.5:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep, cur = [], 0.0
    for a, b in merged:
        if a - cur >= min_keep:
            keep.append((cur, a))
        cur = b
    if duration - cur >= min_keep:
        keep.append((cur, duration))
    return keep


class TimeMap:
    """元動画の時刻 → 編集後の時刻"""

    def __init__(self, keep: list[tuple[float, float]]):
        self.keep = keep
        self.starts = [a for a, _ in keep]
        self.offsets, total = [], 0.0
        for a, b in keep:
            self.offsets.append(total)
            total += b - a
        self.total = total

    def map(self, t: float) -> float | None:
        """カットされた区間の時刻は None"""
        i = bisect_right(self.starts, t) - 1
        if i < 0:
            return None
        a, b = self.keep[i]
        return self.offsets[i] + (t - a) if t <= b else None

    def map_forward(self, t: float) -> float:
        """カット区間なら次に残っている場所へ寄せる（チャプター用）"""
        m = self.map(t)
        if m is not None:
            return m
        for (a, _), off in zip(self.keep, self.offsets):
            if a >= t:
                return off
        return self.total


def remap_chapters(chapters: list[dict], tm: TimeMap) -> list[dict]:
    out: list[dict] = []
    for ch in sorted(chapters, key=lambda c: parse_time(c["time"])):
        t = tm.map_forward(parse_time(ch["time"]))
        if out and t - out[-1]["sec"] < 10:   # YouTube はチャプター同士が10秒以上必要
            continue
        out.append({"sec": t, "time": fmt_time(t), "title": ch["title"]})
    if out:
        out[0]["sec"], out[0]["time"] = 0.0, fmt_time(0)
    return out


def remap_transcript(segments: list[dict], tm: TimeMap) -> list[dict]:
    out = []
    for s in segments:
        a, b = tm.map(s["start"]), tm.map(s["end"])
        if a is None and b is None:
            continue
        a = a if a is not None else tm.map_forward(s["start"])
        b = b if b is not None else a + min(3.0, s["end"] - s["start"])
        if b > a:
            out.append({"start": round(a, 2), "end": round(b, 2), "text": s["text"]})
    return out
