"""② 文字起こし（faster-whisper、手元のPCで実行するので API 代はかからない）
音声の読み込みは ffmpeg で行い、20分ずつ区切って処理する（長い配信でもメモリを使いすぎない）。"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .config import Settings
from .gpu import cuda_installed, has_nvidia_gpu
from .utils import NO_WINDOW, ToolError, fmt_srt_time, probe, read_json, require_binary, write_json

SR = 16000
CHUNK = 20 * 60  # 秒


def load_audio(video: Path, start: float, duration: float) -> np.ndarray:
    """指定区間の音声を 16kHz モノラルの float32 で読み込む"""
    require_binary("ffmpeg")
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(video),
         "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **NO_WINDOW,
    )
    if proc.returncode != 0:
        raise ToolError("音声を読み込めませんでした: " + proc.stderr.decode("utf-8", "replace")[-500:])
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(settings: Settings, video: Path, job: Path, *, log=print) -> list[dict]:
    out = job / "transcript.json"
    if out.exists():
        log("  文字起こし済みのデータを使います")
        return read_json(out)
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise ToolError("faster-whisper が入っていません。pip install -r requirements.txt を実行してください。") from e

    total = probe(video)["duration"]
    device = settings.whisper_device
    if device == "auto":
        if has_nvidia_gpu():
            attempts = [("cuda", "float16"), ("cpu", "int8")]
        else:
            attempts = [("cpu", "int8")]
            log("  NVIDIA の GPU が無いので、CPU で文字起こしします（正常です）。")
            if settings.whisper_model.startswith("large"):
                log("  ※ 時間がかかりすぎる場合は「設定」→「文字起こしの精度」を small にすると速くなります。")
    else:
        attempts = [(device, "float16" if device == "cuda" else "int8")]
    last_err: Exception | None = None
    for dev, ctype in attempts:
        try:
            log(f"  文字起こし中（モデル {settings.whisper_model} / {dev}）...長い配信は時間がかかります")
            log("  ※ 初回は文字起こし用のデータをダウンロードするので、少し待ちます")
            model = WhisperModel(settings.whisper_model, device=dev, compute_type=ctype)
            result: list[dict] = []
            start = 0.0
            while start < total:
                audio = load_audio(video, start, min(CHUNK, total - start))
                if audio.size:
                    segments, _info = model.transcribe(
                        audio, language=settings.language or None, vad_filter=True,
                        beam_size=5, condition_on_previous_text=False,
                    )
                    for seg in segments:  # ジェネレータなのでここで実際に処理が進む
                        text = seg.text.strip()
                        if text:
                            result.append({"start": round(start + seg.start, 2),
                                           "end": round(start + seg.end, 2), "text": text})
                start += CHUNK
                pct = min(100, start / total * 100) if total else 100
                log(f"    文字起こし {pct:.0f}%（{int(min(start, total) // 60)}分まで）")
            write_json(out, result)
            write_srt(result, job / "transcript.srt")
            return result
        except ToolError:
            raise
        except Exception as e:  # GPU のライブラリが無い場合などは CPU でやり直す
            last_err = e
            if dev == "cuda" and len(attempts) > 1:
                if not cuda_installed():
                    log("  NVIDIA の GPU はありますが、GPU 用の部品がまだ入っていないので CPU で続けます。\n"
                        "  ※「設定」タブの「GPU を使えるようにする」を押すと、次から速くなります。")
                else:
                    log("  GPU で動かせなかったので CPU で続けます。グラフィックボードのドライバを最新にすると直ることがあります。")
                log(f"    （詳細: {type(e).__name__}: {str(e)[:200]}）")
                continue
            break
    raise ToolError(f"文字起こしに失敗しました: {last_err}")


def write_srt(segments: list[dict], path: Path) -> None:
    lines = []
    for i, s in enumerate(segments, 1):
        lines += [str(i), f"{fmt_srt_time(s['start'])} --> {fmt_srt_time(s['end'])}", s["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")
