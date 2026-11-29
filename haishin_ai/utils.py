"""時間の変換、ffmpeg 呼び出しなどの共通処理"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


# Windows で GUI から ffmpeg を呼ぶとき、黒いコンソール窓を出さない
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class ToolError(RuntimeError):
    """ユーザーに見せるエラー（スタックトレース不要なもの）"""


def fmt_time(sec: float) -> str:
    """秒 → "H:MM:SS" 形式"""
    sec = max(0, int(round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"


def fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_time(value: Any) -> float:
    """ "1:02:03" / "02:03" / "123" / 123.4 → 秒"""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    parts = text.split(":")
    if not 2 <= len(parts) <= 3:
        raise ValueError(f"時間の形式が読めません: {value!r}")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def require_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ToolError(
            f"{name} が見つかりません。README の「インストール」の手順で ffmpeg を入れてください。"
        )
    return path


def run(cmd: list[str], *, capture: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
        encoding="utf-8",
        errors="replace",
        **NO_WINDOW,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-2000:]
        raise ToolError(f"コマンドが失敗しました: {' '.join(cmd[:3])} ...\n{tail}")
    return proc


def probe(path: Path) -> dict:
    """ffprobe で長さ・解像度・fps を取得"""
    require_binary("ffprobe")
    out = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]).stdout
    data = json.loads(out)
    info = {"duration": float(data["format"].get("duration", 0)), "width": 0, "height": 0,
            "fps": 30.0, "has_audio": False}
    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and not info["width"]:
            info["width"] = int(st.get("width", 0))
            info["height"] = int(st.get("height", 0))
            rate = st.get("avg_frame_rate") or st.get("r_frame_rate") or "30/1"
            try:
                num, den = rate.split("/")
                if float(den):
                    info["fps"] = round(float(num) / float(den), 3)
            except (ValueError, ZeroDivisionError):
                pass
        elif st.get("codec_type") == "audio":
            info["has_audio"] = True
    return info


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
