"""③ 数値化：音量・無音区間・コメントの勢い・画面のサンプル"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .utils import NO_WINDOW, ToolError, fmt_time, read_json, require_binary, run, write_json

SAMPLE_RATE = 8000
SILENCE_DB = -45.0


def audio_levels(video: Path, job: Path, *, log=print) -> list[float]:
    """1秒ごとの音量（dBFS）"""
    out = job / "levels.json"
    if out.exists():
        return read_json(out)
    require_binary("ffmpeg")
    log("  音量を解析中...")
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-f", "s16le", "-"],
        stdout=subprocess.PIPE,
        **NO_WINDOW,
    )
    levels: list[float] = []
    chunk = SAMPLE_RATE * 2  # 1秒分（16bit）
    assert proc.stdout
    while True:
        buf = proc.stdout.read(chunk)
        if not buf:
            break
        a = np.frombuffer(buf[: len(buf) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
        rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
        levels.append(round(20 * np.log10(rms) if rms > 1e-6 else -120.0, 1))
    if proc.wait() != 0 and not levels:
        raise ToolError("音声を読み込めませんでした（動画に音声が無い可能性があります）")
    write_json(out, levels)
    return levels


def silences(levels: list[float], *, min_len: float = 5.0, threshold: float = SILENCE_DB) -> list[tuple[float, float]]:
    """一定時間以上 音がほぼ無い区間"""
    result, start = [], None
    for i, db in enumerate(levels + [0.0]):
        if db < threshold:
            start = i if start is None else start
        elif start is not None:
            if i - start >= min_len:
                result.append((float(start), float(i)))
            start = None
    return result


def chat_per_second(chat: list[dict], duration: float) -> list[int]:
    counts = [0] * (int(duration) + 1)
    for m in chat:
        i = int(m["t"])
        if 0 <= i < len(counts):
            counts[i] += 1
    return counts


def extract_frames(video: Path, job: Path, duration: float, count: int, *, log=print) -> list[dict]:
    """AI に見せる画面を等間隔で切り出す"""
    if count <= 0 or duration <= 0:
        return []
    fdir = job / "frames"
    fdir.mkdir(exist_ok=True)
    log(f"  画面を {count} 枚切り出し中...")
    frames = []
    for i in range(count):
        t = duration * (i + 0.5) / count
        path = fdir / f"frame_{i:03d}.jpg"
        if not path.exists():
            try:
                run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                     "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "5", str(path)])
            except ToolError:
                continue
        if path.exists():
            frames.append({"t": t, "label": fmt_time(t), "path": str(path)})
    return frames
