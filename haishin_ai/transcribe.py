"""② 文字起こし（faster-whisper、手元のPCで実行するので API 代はかからない）"""
from __future__ import annotations

from pathlib import Path

from .config import Settings
from .utils import ToolError, fmt_srt_time, read_json, write_json


def transcribe(settings: Settings, video: Path, job: Path, *, log=print) -> list[dict]:
    out = job / "transcript.json"
    if out.exists():
        log("  文字起こし済みのデータを使います")
        return read_json(out)
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise ToolError("faster-whisper が入っていません。pip install -r requirements.txt を実行してください。") from e

    device = settings.whisper_device
    attempts = [("cuda", "float16"), ("cpu", "int8")] if device == "auto" else \
        [(device, "float16" if device == "cuda" else "int8")]
    last_err: Exception | None = None
    for dev, ctype in attempts:
        try:
            log(f"  文字起こし中（モデル {settings.whisper_model} / {dev}）...長い配信は時間がかかります")
            model = WhisperModel(settings.whisper_model, device=dev, compute_type=ctype)
            segments, info = model.transcribe(
                str(video), language=settings.language or None, vad_filter=True,
                beam_size=5, condition_on_previous_text=False,
            )
            result = []
            for seg in segments:  # ジェネレータなのでここで実際に処理が進む
                text = seg.text.strip()
                if text:
                    result.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": text})
                    if len(result) % 100 == 0:
                        pct = seg.end / info.duration * 100 if info.duration else 0
                        log(f"    文字起こし {pct:.0f}%（{int(seg.end // 60)}分まで）")
            write_json(out, result)
            write_srt(result, job / "transcript.srt")
            return result
        except Exception as e:  # GPU のライブラリが無い場合などは CPU でやり直す
            last_err = e
            if dev == "cuda" and len(attempts) > 1:
                log(f"  GPU で動かせなかったので CPU に切り替えます（{type(e).__name__}）")
                continue
            break
    raise ToolError(f"文字起こしに失敗しました: {last_err}")


def write_srt(segments: list[dict], path: Path) -> None:
    lines = []
    for i, s in enumerate(segments, 1):
        lines += [str(i), f"{fmt_srt_time(s['start'])} --> {fmt_srt_time(s['end'])}", s["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")
