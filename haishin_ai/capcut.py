"""⑥-B 編集：CapCut（無料版でOK）のプロジェクト（ドラフト）を自動で作る。
CapCut を開くと、カット済みのタイムラインと字幕が並んだ状態で始められる。"""
from __future__ import annotations

from pathlib import Path

from .utils import ToolError


def build_capcut_draft(drafts_dir: str, name: str, video: Path, keep: list[tuple[float, float]],
                       *, width: int, height: int, fps: float, srt: Path | None,
                       chapters: list[dict] | None = None, log=print) -> Path:
    try:
        import pycapcut as cc
    except ImportError as e:
        raise ToolError("pycapcut が入っていません。pip install -r requirements.txt を実行してください。") from e

    root = Path(drafts_dir) if drafts_dir else None
    if not root or not root.exists():
        raise ToolError(
            "CapCut のドラフト保存先が見つかりません。CapCut を一度起動して新しいプロジェクトを作ってから、"
            "もう一度実行してください。場所が違う場合は .env の CAPCUT_DRAFTS_DIR に設定してください。\n"
            f"（探した場所: {drafts_dir or '未設定'}）"
        )

    folder = cc.DraftFolder(str(root))
    script = folder.create_draft(name, width or 1920, height or 1080, int(round(fps or 30)),
                                 allow_replace=True)
    script.add_track(cc.TrackType.video)
    material = cc.VideoMaterial(str(video.resolve()))
    cursor = 0.0
    for a, b in keep:
        seg = cc.VideoSegment(
            material,
            cc.trange_seconds(cursor, duration=b - a),
            source_timerange=cc.trange_seconds(a, duration=b - a),
        )
        script.add_segment(seg)
        cursor += b - a

    if srt and srt.exists() and srt.stat().st_size > 0:
        script.import_srt(str(srt), "字幕")

    if chapters:
        # チャプターの見出しを画面上部に3秒ずつ表示（不要なら CapCut 上でトラックごと削除）
        script.add_track(cc.TrackType.text, "チャプター")
        for ch in chapters:
            start = float(ch["sec"])
            dur = min(3.0, max(0.5, cursor - start))
            if start >= cursor:
                continue
            script.add_segment(cc.TextSegment(
                ch["title"], cc.trange_seconds(start, duration=dur),
                style=cc.TextStyle(size=8.0, bold=True, color=(1.0, 1.0, 1.0)),
                border=cc.TextBorder(color=(0.0, 0.0, 0.0)),
                clip_settings=cc.ClipSettings(transform_y=0.8),
            ), "チャプター")

    script.save()
    path = root / name
    log(f"  CapCut のドラフトを作りました: {path}")
    return path
