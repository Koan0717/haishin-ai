"""⑥-A 編集：ffmpeg でカット済みの動画を書き出す（CapCut を開かなくても完成品ができる）"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .utils import NO_WINDOW, ToolError, require_binary


def _ffmpeg_major() -> int:
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, **NO_WINDOW).stdout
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


def _time_exprs(keep: list[tuple[float, float]]) -> tuple[str, str]:
    """select 用の「残す区間」の式と、setpts 用の「新しい時刻」の式。
    元の各コマの時刻をそのまま使って詰めるので、コマ抜けのある配信録画でも映像と音声がずれない。
    （ffmpeg は読み込み時に開始時刻を 0 にそろえるので、ここでは 0 秒始まりとして扱う）"""
    sel = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)
    shift, cum = [], 0.0
    for a, b in keep:
        shift.append(f"between(T,{a:.3f},{b:.3f})*{a - cum:.6f}")
        cum += b - a
    pts = f"(T-({'+'.join(shift)}))/TB"
    return sel, pts


def render(video: Path, keep: list[tuple[float, float]], out: Path, *, fps: float,
           has_audio: bool = True, loudnorm: bool = True, encoder: str = "libx264",
           log=print) -> Path:
    require_binary("ffmpeg")
    if not keep:
        raise ToolError("残る区間がありません（カットが多すぎます）。plan.json を確認してください。")
    sel, pts = _time_exprs(keep)
    graph = f"[0:v]select='{sel}',setpts='{pts}'[v]"
    if has_audio:
        # 区間のつなぎ目の小さな隙間は aresample で埋める（プツッという音や音ズレを防ぐ）
        graph += f";[0:a]aselect='{sel}',asetpts='{pts}',aresample=async=1:first_pts=0"
        graph += ",loudnorm=I=-14:TP=-1.5:LRA=11[a]" if loudnorm else "[a]"
    script = out.with_suffix(".filter.txt")
    script.write_text(graph, encoding="utf-8")

    graph_opt = ["-/filter_complex", str(script)] if _ffmpeg_major() >= 7 else \
        ["-filter_complex_script", str(script)]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y",
           "-i", str(video),
           *graph_opt, "-map", "[v]"]
    if has_audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    # 本来の fps（60 など）の一定フレームレートで書き出す。コマ抜けの所だけ前のコマを繰り返す
    cmd += [*_encoder_args(encoder), "-fps_mode", "cfr", "-r", f"{fps:g}", "-g", f"{round(fps * 2)}",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(out)]
    log(f"  動画を書き出し中（{len(keep)} 区間をつなぎます）...長い配信は時間がかかります")
    total = sum(b - a for a, b in keep)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", **NO_WINDOW)
    assert proc.stdout
    shown = -1
    for line in proc.stdout:  # -progress の出力から進み具合を読む
        if line.startswith("out_time_us=") and total > 0:
            try:
                pct = int(int(line.split("=", 1)[1]) / 1e6 / total * 100)
            except ValueError:
                continue
            if pct // 5 > shown:
                shown = pct // 5
                log(f"    書き出し {min(pct, 100)}%")
    err = proc.stderr.read() if proc.stderr else ""
    if proc.wait() != 0:
        log(err[-1500:])
        hint = "" if encoder == "libx264" else "（.env の HAISHIN_VIDEO_ENCODER を libx264 に戻すと動くことがあります）"
        raise ToolError(f"ffmpeg での書き出しに失敗しました{hint}")
    script.unlink(missing_ok=True)
    return out
