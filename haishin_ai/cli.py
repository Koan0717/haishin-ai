"""コマンド入口
  python -m haishin_ai run <URL>       取得→分析→編集まで全部
  python -m haishin_ai analyze <URL>   分析と編集プラン作成まで（編集はしない）
  python -m haishin_ai edit <URL>      plan.json の内容で編集だけやり直す
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .analyze import analyze, build_prompt
from .capcut import build_capcut_draft
from .config import load_settings, prepare_environment
from .fetch import fetch, find_video, job_dir_for
from .plan import TimeMap, keep_segments, make_plan, remap_chapters, remap_transcript
from .render import render
from .report import write_report
from .signals import audio_levels, extract_frames
from .timeline import build_timeline, silence_summary
from .transcribe import transcribe, write_srt
from .utils import ToolError, fmt_time, probe, read_json, write_json


def log(msg: str) -> None:
    print(msg, flush=True)


def step_analyze(settings, source: str, args, log=log) -> Path:
    job = job_dir_for(settings, source)
    log(f"\n[1/5] 素材を取得  → {job}")
    meta = fetch(settings, source, job, log=log)
    video = find_video(job)
    duration = meta["local_duration"]

    log("\n[2/5] 文字起こし")
    transcript = transcribe(settings, video, job, log=log)

    log("\n[3/5] 音量・コメント・画面を解析")
    levels = audio_levels(video, job, log=log) if meta.get("local_has_audio") else []
    chat = read_json(job / "chat.json") if (job / "chat.json").exists() else []
    timeline, rows = build_timeline(duration, transcript, levels, chat)
    (job / "timeline.txt").write_text(timeline, encoding="utf-8")
    frames = extract_frames(video, job, duration, settings.frames if args.ai != "offline" else 0, log=log)

    log(f"\n[4/5] AI で分析（{args.ai}）")
    prompt = build_prompt(meta, timeline, silence_summary(levels), len(chat))
    analyses = analyze(settings, args.ai, meta, prompt, frames, job,
                       offline_inputs=(levels, rows), log=log)
    primary = next(iter(analyses))
    plan = make_plan(analyses[primary], duration, levels, min_confidence=args.confidence,
                     silence_cut=args.silence, provider=primary)
    write_json(job / "plan.json", plan)
    write_json(job / "rows.json", rows)
    report = write_report(job / "report.html", meta, analyses, rows)
    cut_total = duration - sum(b - a for a, b in keep_segments(plan))
    log(f"  レポート: {report.resolve()}")
    log(f"  編集プラン: {(job / 'plan.json').resolve()}（カット {len([c for c in plan['cuts'] if c['enabled']])} か所、"
        f"約 {fmt_time(cut_total)} 短くなります）")
    return job


def step_edit(settings, source: str, args, log=log) -> list[str]:
    job = Path(source) if Path(source).is_dir() else job_dir_for(settings, source)
    if not (job / "plan.json").exists():
        raise ToolError("plan.json がありません。先に analyze を実行してください。")
    meta, plan = read_json(job / "meta.json"), read_json(job / "plan.json")
    video = find_video(job)
    vinfo = probe(video)  # 古い版で保存した fps が半端な値のこともあるので、毎回調べ直す
    keep = keep_segments(plan)
    tm = TimeMap(keep)
    out = job / "output"
    out.mkdir(exist_ok=True)

    log("\n[5/5] 編集")
    transcript = read_json(job / "transcript.json") if (job / "transcript.json").exists() else []
    srt = out / "edited.srt"
    write_srt(remap_transcript(transcript, tm), srt)
    chapters = remap_chapters(plan.get("chapters", []), tm)
    chap_text = "\n".join(f"{c['time']} {c['title']}" for c in chapters)
    (out / "chapters.txt").write_text(chap_text, encoding="utf-8")
    analyses = {p.stem.removeprefix("analysis_"): read_json(p) for p in sorted(job.glob("analysis_*.json"))}
    desc = next((a.get("description", "") for a in analyses.values() if a.get("description")), "")
    (out / "description.txt").write_text(f"{desc}\n\n{chap_text}\n", encoding="utf-8")

    done = [f"元の長さ {fmt_time(plan['duration'])} → 編集後 {fmt_time(tm.total)}（{len(keep)} 区間）",
            f"字幕: {srt.resolve()}", f"チャプター＋概要欄: {(out / 'description.txt').resolve()}"]
    if not args.no_capcut:
        try:
            title = re.sub(r'[\\/:*?"<>|]', "", meta.get("title") or job.name)[:40]
            path = build_capcut_draft(
                settings.capcut_drafts_dir, f"AI編集_{title}", video, keep,
                width=vinfo["width"], height=vinfo["height"], fps=vinfo["fps"],
                srt=srt if plan.get("subtitles", True) else None, chapters=chapters, log=log)
            done.append(f"CapCut ドラフト: {path}（CapCut を開くと一覧に出ます）")
        except ToolError as e:
            log(f"  CapCut のドラフトは作れませんでした: {e}")
            done.append("CapCut ドラフト: 作成できず（上のメッセージを参照）")
    if not args.no_render:
        mp4 = render(video, keep, out / "edited.mp4", fps=vinfo["fps"],
                     has_audio=vinfo["has_audio"], loudnorm=plan.get("loudnorm", True),
                     encoder=settings.video_encoder, log=log)
        done.append(f"編集済み動画: {mp4.resolve()}")

    rows = read_json(job / "rows.json") if (job / "rows.json").exists() else []
    if analyses:
        write_report(job / "report.html", meta, analyses, rows, "\n".join(done))
    log("\n完了しました:\n  " + "\n  ".join(done))
    log(f"  レポート: {(job / 'report.html').resolve()}")
    return done


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    prepare_environment()
    settings = load_settings()
    p = argparse.ArgumentParser(prog="haishin_ai", description="配信アーカイブの自動分析＆編集")
    sub = p.add_subparsers(dest="cmd")
    for name, help_ in [("run", "取得→分析→編集まで全部"), ("analyze", "分析と編集プラン作成まで"),
                        ("edit", "plan.json の内容で編集")]:
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("source", help="動画の URL、ローカルの動画ファイル、または作業フォルダ")
        sp.add_argument("--ai", default=settings.provider,
                        choices=["claude", "openai", "gemini", "all", "offline"],
                        help="分析に使う AI（all=キーがある AI 全部 / offline=AI なしの簡易分析）")
        sp.add_argument("--confidence", default="中", choices=["高", "中", "低"],
                        help="この確信度以上のカット案だけ採用（既定: 中）")
        sp.add_argument("--silence", type=float, default=0.0,
                        help="この秒数以上の無音を自動でカット（例: 8）。0 なら無効")
        sp.add_argument("--no-render", action="store_true", help="mp4 の書き出しをしない")
        sp.add_argument("--no-capcut", action="store_true", help="CapCut のドラフトを作らない")
    args = p.parse_args(argv)

    if not args.cmd:  # ダブルクリック起動用の対話モード
        src = input("分析する動画の URL（またはファイルのパス）を貼り付けて Enter: ").strip().strip('"')
        if not src:
            return
        args = p.parse_args(["run", src])

    try:
        if args.cmd in ("run", "analyze"):
            job = step_analyze(settings, args.source, args)
            if args.cmd == "run":
                step_edit(settings, str(job), args)
        else:
            step_edit(settings, args.source, args)
    except ToolError as e:
        log(f"\nエラー: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        log("\n中断しました（もう一度実行すると途中から再開します）")
        sys.exit(130)
