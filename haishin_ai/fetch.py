"""① 取得：URL（YouTube / Twitch など）またはローカルの動画ファイルから素材を集める"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .config import Settings
from .utils import ToolError, probe, read_json, write_json

META_KEYS = [
    "id", "title", "description", "uploader", "channel", "channel_follower_count",
    "duration", "view_count", "like_count", "comment_count", "concurrent_view_count",
    "upload_date", "release_timestamp", "tags", "categories", "webpage_url",
    "extractor_key", "was_live", "is_live", "chapters",
]


def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name)[:80] or "video"


def job_dir_for(settings: Settings, source: str) -> Path:
    """同じ入力なら同じフォルダを使う（途中から再開できるように）"""
    p = Path(source)
    if p.exists():
        key = "local_" + _safe(p.stem)
    else:
        m = re.search(r"(?:v=|youtu\.be/|/videos/|/live/|/shorts/)([\w\-]+)", source)
        key = _safe(m.group(1)) if m else _safe(source.split("//")[-1])
    return settings.work_dir / key


def fetch(settings: Settings, source: str, job: Path, *, log=print) -> dict:
    job.mkdir(parents=True, exist_ok=True)
    meta_path = job / "meta.json"
    video = find_video(job)
    if video and meta_path.exists():
        log(f"  取得済みの素材を使います: {video.name}")
        return read_json(meta_path)

    src = Path(source)
    if src.exists():
        meta = _fetch_local(src, job, log)
    else:
        meta = _fetch_url(settings, source, job, log)

    video = find_video(job)
    if not video:
        raise ToolError("動画ファイルを取得できませんでした。")
    meta.update({"local_" + k: v for k, v in probe(video).items()})
    write_json(meta_path, meta)
    return meta


def find_video(job: Path) -> Path | None:
    for ext in ("mp4", "mkv", "webm", "mov", "flv"):
        p = job / f"video.{ext}"
        if p.exists():
            return p
    return None


def _fetch_local(src: Path, job: Path, log) -> dict:
    dest = job / f"video{src.suffix.lower()}"
    log(f"  ローカルファイルをコピー: {src}")
    shutil.copy2(src, dest)
    return {"title": src.stem, "source": str(src), "extractor_key": "local"}


def _fetch_url(settings: Settings, url: str, job: Path, log) -> dict:
    try:
        import yt_dlp
    except ImportError as e:
        raise ToolError("yt-dlp が入っていません。pip install -r requirements.txt を実行してください。") from e

    h = settings.max_height
    opts = {
        "format": f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b",
        "outtmpl": str(job / "video.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "writesubtitles": True,
        "subtitleslangs": ["live_chat"],   # YouTube のチャットリプレイ
        "quiet": True,
        "no_warnings": True,
        "noprogress": False,
    }
    log("  動画の情報を取得中...")
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("is_live"):
            raise ToolError("この配信はまだ放送中です。配信が終わってアーカイブになってから実行してください。")
        log(f"  ダウンロード中: {info.get('title')}（長さ {info.get('duration')} 秒）")
        info = ydl.extract_info(url, download=True)
        info = ydl.sanitize_info(info)

    meta = {k: info.get(k) for k in META_KEYS if info.get(k) is not None}
    meta["source"] = url
    write_json(job / "info_full.json", {k: v for k, v in info.items()
                                         if k not in ("formats", "thumbnails", "requested_formats")})

    chat = _parse_youtube_live_chat(job)
    if chat is None:
        chat = _download_chat(url, log)
    if chat:
        write_json(job / "chat.json", chat)
        log(f"  コメント {len(chat)} 件を取得しました")
    else:
        log("  コメント（チャット）は取得できませんでした。コメント無しで分析します。")
    return meta


def _parse_youtube_live_chat(job: Path) -> list[dict] | None:
    files = list(job.glob("*.live_chat.json"))
    if not files:
        return None
    msgs: list[dict] = []
    with files[0].open(encoding="utf-8") as f:
        for line in f:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            act = obj.get("replayChatItemAction", {})
            t = int(act.get("videoOffsetTimeMsec", 0)) / 1000
            for a in act.get("actions", []):
                item = a.get("addChatItemAction", {}).get("item", {})
                r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
                if not r:
                    continue
                text = "".join(run.get("text", "") or
                               (run.get("emoji", {}).get("shortcuts") or [""])[0]
                               for run in r.get("message", {}).get("runs", []))
                msgs.append({"t": round(t, 2), "text": text,
                             "author": r.get("authorName", {}).get("simpleText", ""),
                             "paid": "liveChatPaidMessageRenderer" in item})
    return msgs


def _download_chat(url: str, log) -> list[dict]:
    """Twitch など：chat-downloader でチャットを取得（失敗しても止めない）"""
    try:
        from chat_downloader import ChatDownloader
    except ImportError:
        return []
    log("  コメント（チャット）を取得中...（数分かかることがあります）")
    msgs = []
    try:
        for m in ChatDownloader().get_chat(url):
            t = m.get("time_in_seconds")
            if t is None:
                continue
            msgs.append({"t": round(float(t), 2), "text": m.get("message", ""),
                         "author": (m.get("author") or {}).get("name", ""),
                         "paid": m.get("message_type") in ("paid_message", "cheer")})
    except Exception as e:  # 外部サイトの仕様変更でよく壊れるため
        log(f"  チャット取得に失敗しました（{type(e).__name__}: {e}）")
    return msgs
