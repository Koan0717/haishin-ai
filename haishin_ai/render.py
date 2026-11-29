"""⑥-A 編集：ffmpeg でカット済みの動画を書き出す（CapCut を開かなくても完成品ができる）"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .utils import ToolError, require_binary


def _ffmpeg_major() -> int:
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    m = re.search(r"ffmpeg version n?(\d+)", out)
    return int(m.group(1)) if m else 6


def _encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", "21"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "21", "-qp_p", "21"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]


def render(video: Path, keep: list[tuple[float, float]], out: Path, *, fps: float,
           has_audio: bool = True, loudnorm: bool = True, encoder: str = "libx264",
           log=print) -> Path:
    require_binary("ffmpeg")
    if not keep:
        raise ToolError("残る区間がありません（カットが多すぎます）。plan.json を確認してください。")
    expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)
    graph = f"[0:v]select='{expr}',setpts=N/FRAME_RATE/TB[v]"
    if has_audio:
        graph += f";[0:a]aselect='{expr}',asetpts=N/SR/TB"
        graph += ",loudnorm=I=-14:TP=-1.5:LRA=11[a]" if loudnorm else "[a]"
    script = out.with_suffix(".filter.txt")
    script.write_text(graph, encoding="utf-8")

    graph_opt = ["-/filter_complex", str(script)] if _ffmpeg_major() >= 7 else \
        ["-filter_complex_script", str(script)]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-stats", "-y", "-i", str(video),
           *graph_opt, "-map", "[v]"]
    if has_audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += [*_encoder_args(encoder), "-r", f"{fps:g}", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(out)]
    log(f"  動画を書き出し中（{len(keep)} 区間をつなぎます）...長い配信は時間がかかります")
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        hint = "" if encoder == "libx264" else "（.env の HAISHIN_VIDEO_ENCODER を libx264 に戻すと動くことがあります）"
        raise ToolError(f"ffmpeg での書き出しに失敗しました{hint}")
    script.unlink(missing_ok=True)
    return out
