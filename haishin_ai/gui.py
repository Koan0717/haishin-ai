"""GUI 版（gui.bat / HaishinAI.exe から起動）
  実行タブ      : ①動画を指定 → ②分析のしかた → ③開始 の順に進むだけ
  カットの確認  : AI のカット案を1つずつ再生して確かめ、オン/オフしてから編集
  設定タブ      : API キーなどを画面から保存（.env に書き込む）
  右上の「？」  : 使い方と、最初に何をすればいいか
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from types import SimpleNamespace

import customtkinter as ctk

from . import __author__, __url__, __version__
from .cli import step_analyze, step_edit
from .config import app_dir, load_settings, prepare_environment
from .fetch import find_video
from .gpu import cuda_installed, gpu_name, has_nvidia_gpu, install_cuda
from .plan import TimeMap, keep_segments
from .utils import ToolError, fmt_time, parse_time, read_json, write_json

APP_NAME = "配信AI"
FONT_FAMILY = "Yu Gothic UI" if sys.platform == "win32" else "Noto Sans CJK JP"
ACCENT = ("#5b3fd9", "#8f7bff")
OK = ("#1f9d6b", "#3fcf98")
MUTED = ("gray40", "gray65")
CARD = ("gray95", "gray17")
WARN_BG = ("#fff3d6", "#3d3220")
CONF_COLOR = {"高": ("#d64545", "#e36060"), "中": ("#d9822b", "#e0964a"), "低": ("#3b82c4", "#5a9be0")}

AI_CHOICES = {"Claude": "claude", "OpenAI": "openai", "Gemini": "gemini", "全部で比較": "all", "AIなし": "offline"}
AI_HELP = {
    "Claude": "おすすめ。長い配信の文字起こしを丸ごと読んで、日本語で細かく分析します。",
    "OpenAI": "ChatGPT の会社の AI で分析します。",
    "Gemini": "Google の AI で分析します。",
    "全部で比較": "API キーが入っている AI 全部で分析し、レポートで見比べます（料金はそれぞれにかかります）。",
    "AIなし": "無料。AI を使わず、無音とコメント数だけで簡易的にカット案を作ります。お試し用。",
}
STAGES = ["取得", "文字起こし", "解析", "AI分析", "編集"]
KEY_LINKS = {
    "ANTHROPIC_API_KEY": "https://console.anthropic.com/settings/keys",
    "OPENAI_API_KEY": "https://platform.openai.com/api-keys",
    "GEMINI_API_KEY": "https://aistudio.google.com/apikey",
}

HELP_SECTIONS = [
    ("このアプリでできること",
     "配信アーカイブの URL を貼るだけで、AI が次のことをしてくれます。\n"
     "・どこで盛り上がって、どこで見ている人が離れやすいかを分析\n"
     "・伸びない理由と、時刻つきの具体的な改善点を提案\n"
     "・待機画面、離席、長い無音などを自動でカット\n"
     "・字幕、チャプター、概要欄の文章を作成\n"
     "・CapCut のプロジェクトを自動で作成（開けばカット済みの状態から仕上げられます）"),
    ("最初に何をすればいい？（1回だけ）",
     "1. AI の API キーを手に入れる\n"
     "   「設定」タブの「キーを取得」ボタンから、使いたい AI のサイトを開いてキーを作ります。\n"
     "   迷ったら Claude だけで大丈夫です。キーが無くても「AIなし」でお試しはできます。\n"
     "2. 「設定」タブにキーを貼って「保存」を押す\n"
     "3. CapCut を使うなら、CapCut を一度起動してプロジェクトを1つ作っておく\n"
     "   （CapCut の保存先フォルダができるので、このアプリが場所を見つけられるようになります）"),
    ("使い方（毎回）",
     "1. 「実行」タブの ① に、YouTube か Twitch のアーカイブの URL を貼る\n"
     "   （手元の録画ファイルなら「ファイルを選ぶ」）\n"
     "2. ② で使う AI を選ぶ\n"
     "3. ③ の「開始」を押す → 終わるまで待つ（ウィンドウは閉じないでください）\n"
     "4. 「カットの確認」タブに切り替わったら、カット案を確かめる\n"
     "   ・「▶ 見る」で、消される部分をその場で再生できます\n"
     "   ・残したい部分はチェックを外します\n"
     "5. 「この内容で編集する」を押す\n"
     "6. 終わったら「レポートを見る」「編集済み動画」「CapCut を開く」で結果を確認"),
    ("できあがるもの",
     "・レポート：総評と点数、改善点、離脱しやすい区間、タイトル案、サムネ案など（ブラウザで開きます）\n"
     "・編集済み動画（edited.mp4）：カット済みで、音量も YouTube の基準にそろえた動画\n"
     "・CapCut のプロジェクト：CapCut のホーム画面に「AI編集_タイトル」という名前で出ます\n"
     "  ※ CapCut での最後の書き出し（エクスポート）だけは手で押してください\n"
     "・字幕（edited.srt）：YouTube の字幕としてそのままアップロードできます\n"
     "・概要欄（description.txt）：概要欄の文章と、編集後の時間に合わせたチャプター"),
    ("時間と料金のめやす",
     "・文字起こしはこのパソコンの中で行うので、料金はかかりません。\n"
     "  NVIDIA のグラフィックボードがあると速く、無い場合は長い配信だと時間がかかります。\n"
     "  遅いときは「設定」→「文字起こしの精度」を small にしてください。\n"
     "・初回だけ、文字起こし用のデータ（約1.5GB）を自動でダウンロードします。\n"
     "・AI の分析は、配信1本につき1回だけ API を使います。料金は配信の長さと AI によって変わるので、\n"
     "  最初は短めのアーカイブで試してください。\n"
     "・一度終わった作業（ダウンロード、文字起こし）は保存されるので、やり直しは速くなります。"),
    ("困ったとき",
     "・「GPU で動かせなかった」「CPU で文字起こしします」→ エラーではありません。CPU で続きます。\n"
     "  NVIDIA のグラフィックボードがある PC は、「設定」→「GPU を使えるようにする」で速くなります。\n"
     "・「API キーが正しくありません」→ 設定タブのキーを貼り直して保存してください。\n"
     "・「まだ放送中です」→ 配信が終わってアーカイブになってから実行してください。\n"
     "・CapCut に出てこない → CapCut を一度起動してプロジェクトを作ってから、もう一度編集してください。\n"
     "・アプリが起動しない／途中で止まる → アプリと同じフォルダの gui.log に原因が書かれています。\n"
     "・カットは AI の判断なので間違えることがあります。公開する前に必ず確認してください。\n"
     "・分析・編集するのは自分の動画（または許可をもらった動画）にしてください。"),
]


def open_path(path: Path) -> None:
    if not path.exists():
        messagebox.showwarning("見つかりません", f"{path} がありません")
        return
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif path.suffix == ".html":
        webbrowser.open(path.resolve().as_uri())
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def capcut_exe() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        p = Path(local) / "CapCut" / "Apps" / "CapCut.exe"
        if p.exists():
            return p
    return None


def read_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def write_env(path: Path, updates: dict[str, str]) -> None:
    """.env の該当行だけ書き換える（コメントや他の行はそのまま）"""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    done = set()
    for i, line in enumerate(lines):
        if "=" in line and not line.lstrip().startswith("#"):
            k = line.split("=", 1)[0].strip()
            if k in updates:
                lines[i] = f"{k}={updates[k]}"
                done.add(k)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def asset(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / name


def has_any_key() -> bool:
    return any(os.environ.get(k) for k in KEY_LINKS) or bool(os.environ.get("GOOGLE_API_KEY"))


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("system")
        self.title(f"{APP_NAME} - 配信アーカイブ自動分析＆編集")
        self.geometry("1020x820")
        self.minsize(860, 640)
        if sys.platform == "win32" and asset("icon.ico").exists():
            self.iconbitmap(default=str(asset("icon.ico")))
        self.env_path = app_dir() / ".env"
        f = lambda size, bold=False: ctk.CTkFont(family=FONT_FAMILY, size=size, weight="bold" if bold else "normal")
        self.font, self.font_s, self.font_b = f(14), f(12), f(14, True)
        self.font_h, self.font_title, self.font_step = f(18, True), f(24, True), f(16, True)
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.stage = 0
        self.job: Path | None = None
        self.plan: dict | None = None
        self.cut_vars: list[ctk.BooleanVar] = []
        self.help_win: ctk.CTkToplevel | None = None
        load_settings()  # .env を環境変数に読み込む

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_header()
        self.tabs = ctk.CTkTabview(self, command=self._on_tab)
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 4))
        for name in ("実行", "カットの確認", "設定"):
            self.tabs.add(name)
        self.tabs._segmented_button.configure(font=self.font_b)
        self._build_run(self.tabs.tab("実行"))
        self._build_cuts(self.tabs.tab("カットの確認"))
        self._build_settings(self.tabs.tab("設定"))
        self._build_footer()
        self._refresh_key_banner()
        self.after(100, self._poll)

    # ---------- 上と下の帯 ----------
    def _build_header(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=18, pady=(12, 0))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text=APP_NAME, font=self.font_title, text_color=ACCENT).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(bar, text="配信アーカイブを AI が分析して、カット編集まで自動で行います",
                     font=self.font_s, text_color=MUTED).grid(row=1, column=0, sticky="w")
        ctk.CTkButton(bar, text="？", width=42, height=42, corner_radius=21, font=self.font_h,
                      command=self.open_help).grid(row=0, column=1, rowspan=2, sticky="e")

    def _build_footer(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 8))
        ctk.CTkLabel(bar, text=f"作者: {__author__}　｜　バージョン {__version__}", font=self.font_s,
                     text_color=MUTED).pack(side="left")
        link = ctk.CTkLabel(bar, text="GitHub", font=self.font_s, text_color=ACCENT, cursor="hand2")
        link.pack(side="left", padx=10)
        link.bind("<Button-1>", lambda _e: webbrowser.open(__url__))
        ctk.CTkLabel(bar, text="困ったら右上の「？」", font=self.font_s, text_color=MUTED).pack(side="right")

    # ---------- 使い方ウィンドウ ----------
    def open_help(self) -> None:
        if self.help_win is not None and self.help_win.winfo_exists():
            self.help_win.focus()
            return
        win = ctk.CTkToplevel(self)
        self.help_win = win
        win.title(f"{APP_NAME} の使い方")
        win.geometry("760x700")
        win.transient(self)
        body = ctk.CTkScrollableFrame(win)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        ctk.CTkLabel(body, text=f"{APP_NAME} の使い方", font=self.font_title, text_color=ACCENT,
                     anchor="w").pack(fill="x", padx=8, pady=(4, 10))
        for title, text in HELP_SECTIONS:
            card = ctk.CTkFrame(body, fg_color=CARD, corner_radius=10)
            card.pack(fill="x", padx=6, pady=6)
            ctk.CTkLabel(card, text=title, font=self.font_step, anchor="w").pack(fill="x", padx=14, pady=(10, 2))
            ctk.CTkLabel(card, text=text, font=self.font, anchor="w", justify="left",
                         wraplength=650).pack(fill="x", padx=14, pady=(0, 12))
        card = ctk.CTkFrame(body, fg_color=CARD, corner_radius=10)
        card.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(card, text="作者", font=self.font_step, anchor="w").pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkLabel(card, text=f"{__author__}　（バージョン {__version__}）", font=self.font,
                     anchor="w").pack(fill="x", padx=14)
        link = ctk.CTkLabel(card, text=__url__, font=self.font, text_color=ACCENT, cursor="hand2", anchor="w")
        link.pack(fill="x", padx=14, pady=(0, 12))
        link.bind("<Button-1>", lambda _e: webbrowser.open(__url__))
        ctk.CTkButton(win, text="閉じる", font=self.font_b, width=120, command=win.destroy).pack(pady=(0, 12))
        win.after(150, win.lift)

    # ---------- 実行タブ ----------
    def _card(self, parent, step: str, title: str, hint: str = "") -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12)
        card.pack(fill="x", padx=4, pady=6)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(10, 0))
        if step:
            ctk.CTkLabel(head, text=step, width=30, height=30, corner_radius=15, fg_color=ACCENT,
                         text_color="white", font=self.font_b).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(head, text=title, font=self.font_step).pack(side="left")
        if hint:
            ctk.CTkLabel(card, text=hint, font=self.font_s, text_color=MUTED, anchor="w",
                         justify="left").pack(fill="x", padx=14, pady=(2, 0))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=(6, 12))
        return inner

    def _build_run(self, tab) -> None:
        page = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        page.pack(fill="both", expand=True)
        self.run_page = page

        self.key_banner = ctk.CTkFrame(page, fg_color=WARN_BG, corner_radius=10)
        ctk.CTkLabel(self.key_banner, text="AI の API キーがまだ設定されていません。最初に「設定」タブでキーを入れてください。"
                     "\n（キーが無くても、② で「AIなし」を選べば無料で試せます）",
                     font=self.font, justify="left", anchor="w").pack(side="left", padx=14, pady=10)
        ctk.CTkButton(self.key_banner, text="設定を開く", font=self.font_b, width=110,
                      command=lambda: self.tabs.set("設定")).pack(side="right", padx=14)

        c1 = self._card(page, "1", "動画を指定する", "YouTube・Twitch のアーカイブの URL を貼るか、手元の録画ファイルを選んでください。")
        self.first_card = c1.master
        c1.grid_columnconfigure(0, weight=1)
        self.src = ctk.CTkEntry(c1, font=self.font, height=40,
                                placeholder_text="例）https://www.youtube.com/watch?v=xxxxxxxxxxx")
        self.src.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(c1, text="ファイルを選ぶ", font=self.font, width=130, height=40,
                      command=self._pick_file).grid(row=0, column=1, padx=(8, 0))

        c2 = self._card(page, "2", "分析のしかたを選ぶ")
        ctk.CTkLabel(c2, text="使う AI", font=self.font_b, anchor="w").pack(fill="x")
        default_ai = next((k for k, v in AI_CHOICES.items() if v == load_settings().provider), "Claude")
        self.ai = ctk.StringVar(value=default_ai)
        ctk.CTkSegmentedButton(c2, values=list(AI_CHOICES), variable=self.ai, font=self.font,
                               command=lambda _v: self._update_ai_help()).pack(anchor="w", pady=(4, 2))
        self.ai_help = ctk.CTkLabel(c2, text="", font=self.font_s, text_color=MUTED, anchor="w", justify="left")
        self.ai_help.pack(fill="x")
        self._update_ai_help()

        ctk.CTkLabel(c2, text="分析が終わったら", font=self.font_b, anchor="w").pack(fill="x", pady=(12, 2))
        self.mode = ctk.StringVar(value="check")
        ctk.CTkRadioButton(c2, text="カットを自分で確認してから編集する（おすすめ）", value="check",
                           variable=self.mode, font=self.font).pack(anchor="w", pady=2)
        ctk.CTkRadioButton(c2, text="確認せずに、編集まで全部おまかせ", value="full",
                           variable=self.mode, font=self.font).pack(anchor="w", pady=2)

        self.adv_btn = ctk.CTkButton(c2, text="▶ 詳しい設定（ふだんはそのままで OK）", font=self.font_s,
                                     fg_color="transparent", text_color=ACCENT, hover=False, anchor="w",
                                     command=self._toggle_adv)
        self.adv_btn.pack(anchor="w", pady=(10, 0))
        self.adv = ctk.CTkFrame(c2, fg_color="transparent")
        self.adv.grid_columnconfigure(1, weight=1)
        self.conf = ctk.StringVar(value="中")
        ctk.CTkLabel(self.adv, text="カットの厳しさ", font=self.font).grid(row=0, column=0, sticky="w", pady=4)
        ctk.CTkSegmentedButton(self.adv, values=["高", "中", "低"], variable=self.conf, font=self.font).grid(
            row=0, column=1, sticky="w", padx=10)
        ctk.CTkLabel(self.adv, text="AI の自信が「高」のカットだけ使う／「中」以上を使う／「低」も全部使う",
                     font=self.font_s, text_color=MUTED).grid(row=1, column=0, columnspan=2, sticky="w")
        ctk.CTkLabel(self.adv, text="無音を自動でカット", font=self.font).grid(row=2, column=0, sticky="w", pady=(10, 4))
        self.silence = ctk.CTkEntry(self.adv, font=self.font, width=80, placeholder_text="0")
        self.silence.grid(row=2, column=1, sticky="w", padx=10, pady=(10, 4))
        ctk.CTkLabel(self.adv, text="ここに入れた秒数以上、音がしない部分を消します（例: 8）。0 なら消しません",
                     font=self.font_s, text_color=MUTED).grid(row=3, column=0, columnspan=2, sticky="w")
        self.do_render = ctk.BooleanVar(value=True)
        self.do_capcut = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(self.adv, text="編集済みの動画（mp4）を書き出す　※ CapCut で仕上げるだけなら外すと速い",
                        variable=self.do_render, font=self.font).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ctk.CTkCheckBox(self.adv, text="CapCut のプロジェクトを作る", variable=self.do_capcut,
                        font=self.font).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)

        c3 = self._card(page, "3", "開始する", "長い配信は時間がかかります。終わるまでウィンドウは閉じないでください。")
        c3.grid_columnconfigure(1, weight=1)
        self.start_btn = ctk.CTkButton(c3, text="開始", font=self.font_h, height=48, width=170,
                                       command=self._start)
        self.start_btn.grid(row=0, column=0, rowspan=2, sticky="w")
        self.status = ctk.CTkLabel(c3, text="URL を入れて「開始」を押してください", font=self.font_b, anchor="w")
        self.status.grid(row=0, column=1, sticky="ew", padx=14)
        pills = ctk.CTkFrame(c3, fg_color="transparent")
        pills.grid(row=1, column=1, sticky="w", padx=14, pady=(4, 0))
        self.stage_labels = []
        for i, name in enumerate(STAGES):
            if i:
                ctk.CTkLabel(pills, text="→", font=self.font_s, text_color=MUTED).pack(side="left", padx=2)
            lb = ctk.CTkLabel(pills, text=f" {name} ", font=self.font_s, corner_radius=8, height=26)
            lb.pack(side="left")
            self.stage_labels.append(lb)
        self.progress = ctk.CTkProgressBar(c3, height=10)
        self.progress.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        self.progress.set(0)
        self._set_stage(-1)

        self.result = ctk.CTkFrame(page, fg_color=CARD, corner_radius=12, border_width=2, border_color=OK)
        ctk.CTkLabel(self.result, text="✔ 完了しました", font=self.font_step, text_color=OK).pack(
            anchor="w", padx=14, pady=(10, 4))
        btns = ctk.CTkFrame(self.result, fg_color="transparent")
        btns.pack(fill="x", padx=14, pady=(0, 12))
        self.res_buttons = {
            "report": ctk.CTkButton(btns, text="レポートを見る", font=self.font_b,
                                    command=lambda: self.job and open_path(self.job / "report.html")),
            "video": ctk.CTkButton(btns, text="編集済み動画", font=self.font_b,
                                   command=lambda: self.job and open_path(self.job / "output" / "edited.mp4")),
            "capcut": ctk.CTkButton(btns, text="CapCut を開く", font=self.font_b, command=self._open_capcut),
            "folder": ctk.CTkButton(btns, text="結果フォルダ", font=self.font_b, fg_color="gray40",
                                    command=self._open_output),
        }
        for b in self.res_buttons.values():
            b.pack(side="left", padx=(0, 8))

        log_card = ctk.CTkFrame(page, fg_color="transparent")
        log_card.pack(fill="x", padx=4, pady=(6, 4))
        ctk.CTkLabel(log_card, text="作業の記録（詳しいログ）", font=self.font_s, text_color=MUTED,
                     anchor="w").pack(fill="x")
        self.logbox = ctk.CTkTextbox(log_card, height=170, font=ctk.CTkFont(family=FONT_FAMILY, size=12), wrap="word")
        self.logbox.pack(fill="x")
        self.logbox.configure(state="disabled")
        self.result_anchor = log_card

    def _update_ai_help(self) -> None:
        self.ai_help.configure(text=AI_HELP.get(self.ai.get(), ""))

    def _toggle_adv(self) -> None:
        if self.adv.winfo_manager():
            self.adv.pack_forget()
            self.adv_btn.configure(text="▶ 詳しい設定（ふだんはそのままで OK）")
        else:
            self.adv.pack(fill="x", pady=(4, 0))
            self.adv_btn.configure(text="▼ 詳しい設定を閉じる")

    def _refresh_key_banner(self) -> None:
        if has_any_key():
            self.key_banner.pack_forget()
        elif not self.key_banner.winfo_manager():
            self.key_banner.pack(fill="x", padx=4, pady=(0, 6), before=self.first_card)

    def _set_stage(self, idx: int, done_upto: int | None = None) -> None:
        """idx = 今の工程（-1 で未開始）。done_upto までを完了扱いにする"""
        done_upto = idx - 1 if done_upto is None else done_upto
        for i, lb in enumerate(self.stage_labels):
            if i <= done_upto:
                lb.configure(fg_color=OK, text_color="white", text=f" ✔ {STAGES[i]} ")
            elif i == idx:
                lb.configure(fg_color=ACCENT, text_color="white", text=f" ● {STAGES[i]} ")
            else:
                lb.configure(fg_color=("gray85", "gray30"), text_color=MUTED, text=f" {STAGES[i]} ")

    def _show_result(self, show: bool) -> None:
        if not show:
            self.result.pack_forget()
            return
        out = self.job / "output" if self.job else None
        self.res_buttons["video"].configure(state="normal" if out and (out / "edited.mp4").exists() else "disabled")
        self.res_buttons["capcut"].configure(state="normal" if capcut_exe() else "disabled")
        self.res_buttons["report"].configure(
            state="normal" if self.job and (self.job / "report.html").exists() else "disabled")
        self.result.pack(fill="x", padx=4, pady=6, before=self.result_anchor)

    def _pick_file(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("動画", "*.mp4 *.mkv *.mov *.flv *.webm"), ("すべて", "*.*")])
        if path:
            self.src.delete(0, "end")
            self.src.insert(0, path)

    def _open_output(self) -> None:
        if self.job:
            out = self.job / "output"
            open_path(out if out.exists() else self.job)

    def _open_capcut(self) -> None:
        exe = capcut_exe()
        if exe:
            subprocess.Popen([str(exe)])

    def _args(self) -> SimpleNamespace:
        try:
            silence = float(self.silence.get() or 0)
        except ValueError:
            silence = 0.0
        return SimpleNamespace(ai=AI_CHOICES[self.ai.get()], confidence=self.conf.get(), silence=silence,
                               no_render=not self.do_render.get(), no_capcut=not self.do_capcut.get())

    def _start(self) -> None:
        src = self.src.get().strip().strip('"')
        if not src:
            messagebox.showinfo("動画が指定されていません",
                                "① に動画の URL を貼るか、「ファイルを選ぶ」で録画ファイルを選んでください。")
            return
        if AI_CHOICES[self.ai.get()] != "offline" and not has_any_key():
            if not messagebox.askyesno("API キーがありません",
                                       "AI の API キーが設定されていません。\n「AIなし（無料の簡易分析）」で続けますか？\n\n"
                                       "「いいえ」を押すと設定タブを開きます。"):
                self.tabs.set("設定")
                return
            self.ai.set("AIなし")
            self._update_ai_help()
        full = self.mode.get() == "full"
        self._run_bg(lambda log: self._job_analyze(src, full, log))

    def _job_analyze(self, src: str, full: bool, log):
        settings = load_settings()
        args = self._args()
        job = step_analyze(settings, src, args, log=log)
        self.q.put(("job", job))
        if full:
            step_edit(settings, str(job), args, log=log)
            return "edit", "編集まで完了しました"
        self.q.put(("show_cuts", None))
        return "analyze", "分析が終わりました。「カットの確認」タブで内容を確かめてください"

    # ---------- 共通：裏で動かす ----------
    def _run_bg(self, fn) -> None:
        if self.busy:
            return
        self.busy = True
        self.start_btn.configure(state="disabled", text="処理中…")
        self.edit_btn.configure(state="disabled")
        self._show_result(False)
        self.progress.set(0)
        self.status.configure(text="準備中…")
        self.tabs.set("実行")

        def worker():
            try:
                self.q.put(("done", fn(lambda m: self.q.put(("log", m)))))
            except ToolError as e:
                self.q.put(("error", str(e)))
            except Exception as e:  # 想定外のエラーも画面に出す
                self.q.put(("log", traceback.format_exc()))
                self.q.put(("error", f"想定外のエラー: {type(e).__name__}: {e}"))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_log(self, text: str) -> None:
        self._log(text + "\n")
        for line in text.splitlines():
            m = re.match(r"\s*\[(\d)/5\]", line)
            if m:
                self.stage = int(m.group(1)) - 1
                self._set_stage(self.stage)
                self.status.configure(text=f"{STAGES[self.stage]}中…（{self.stage + 1}/5）")
                self.progress.set(self.stage / 5)
            p = re.search(r"(文字起こし|書き出し) (\d+)%", line)
            if p:
                self.progress.set((self.stage + int(p.group(2)) / 100) / 5)
                self.status.configure(text=f"{STAGES[self.stage]}中… {p.group(2)}%")

    def _poll(self) -> None:
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._handle_log(val)
                elif kind == "job":
                    self.job = val
                elif kind == "show_cuts":
                    self._load_plan()
                elif kind in ("done", "error"):
                    self.busy = False
                    self.start_btn.configure(state="normal", text="開始")
                    self.edit_btn.configure(state="normal" if self.plan else "disabled")
                    if kind == "error":
                        self.status.configure(text="エラーで止まりました（下の記録と「？」→「困ったとき」を見てください）")
                        self._log(f"\nエラー: {val}\n")
                        messagebox.showerror("エラー", val)
                        continue
                    what, msg = val
                    self.status.configure(text=msg)
                    if what == "edit":
                        self._set_stage(-1, done_upto=4)
                        self.progress.set(1)
                        self._load_plan()
                        self._show_result(True)
                    elif what == "analyze":
                        self._set_stage(4, done_upto=3)
                        self.progress.set(0.8)
                        self.tabs.set("カットの確認")
                    else:
                        self.progress.set(1)
                        self._refresh_gpu()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _log(self, text: str) -> None:
        self.logbox.configure(state="normal")
        self.logbox.insert("end", text)
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def _on_tab(self) -> None:
        if self.tabs.get() == "実行":
            self._refresh_key_banner()

    # ---------- カットの確認タブ ----------
    def _build_cuts(self, tab) -> None:
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(tab, fg_color=CARD, corner_radius=12)
        top.grid(row=0, column=0, sticky="ew", padx=4, pady=(4, 6))
        self.cut_title = ctk.CTkLabel(top, text="まだ分析していません", font=self.font_step, anchor="w")
        self.cut_title.pack(fill="x", padx=14, pady=(10, 0))
        ctk.CTkLabel(top, text="AI が「消したほうが見やすくなる」と判断した部分です。チェックが入っている部分が動画から消えます。\n"
                     "「▶ 見る」で消される部分を再生して確かめ、残したい部分はチェックを外してください。",
                     font=self.font_s, text_color=MUTED, anchor="w", justify="left").pack(fill="x", padx=14)
        self.cut_summary = ctk.CTkLabel(top, text="", font=self.font_h, text_color=ACCENT, anchor="w")
        self.cut_summary.pack(fill="x", padx=14, pady=(4, 10))

        self.cut_list = ctk.CTkScrollableFrame(tab)
        self.cut_list.grid(row=1, column=0, sticky="nsew", padx=4)
        self.cut_list.grid_columnconfigure(3, weight=1)
        self._cuts_empty()

        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=4, pady=8)
        ctk.CTkButton(bar, text="全部オン", font=self.font, width=100,
                      command=lambda: self._set_all(True)).pack(side="left")
        ctk.CTkButton(bar, text="全部オフ", font=self.font, width=100,
                      command=lambda: self._set_all(False)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="前に分析した動画を開く", font=self.font, fg_color="gray40",
                      command=self._open_job).pack(side="left")
        self.edit_btn = ctk.CTkButton(bar, text="この内容で編集する  →", font=self.font_h, height=46,
                                      state="disabled", command=self._edit)
        self.edit_btn.pack(side="right")

    def _cuts_empty(self) -> None:
        ctk.CTkLabel(self.cut_list, text="「実行」タブで分析すると、ここにカット案が並びます。",
                     font=self.font, text_color=MUTED).grid(row=0, column=0, columnspan=6, padx=10, pady=20, sticky="w")
        ctk.CTkButton(self.cut_list, text="実行タブへ", font=self.font, width=120,
                      command=lambda: self.tabs.set("実行")).grid(row=1, column=0, columnspan=6, padx=10, sticky="w")

    def _open_job(self) -> None:
        d = filedialog.askdirectory(title="work フォルダの中の、動画ごとのフォルダを選んでください",
                                    initialdir=str(load_settings().work_dir.resolve()))
        if d and (Path(d) / "plan.json").exists():
            self.job = Path(d)
            self._load_plan()
        elif d:
            messagebox.showwarning("分析結果がありません", "このフォルダはまだ分析されていません。")

    def _load_plan(self) -> None:
        if not self.job or not (self.job / "plan.json").exists():
            return
        self.plan = read_json(self.job / "plan.json")
        meta = read_json(self.job / "meta.json") if (self.job / "meta.json").exists() else {}
        self.cut_title.configure(text=f"{meta.get('title', self.job.name)}")
        for w in self.cut_list.winfo_children():
            w.destroy()
        self.cut_vars = []
        for c, h in enumerate(["消す", "区間", "長さ", "理由", "AIの自信", "確認"]):
            ctk.CTkLabel(self.cut_list, text=h, font=self.font_b, text_color=MUTED).grid(
                row=0, column=c, sticky="w", padx=6, pady=(0, 4))
        for i, cut in enumerate(self.plan.get("cuts", []), 1):
            var = ctk.BooleanVar(value=cut.get("enabled", True))
            var.trace_add("write", lambda *_: self._update_summary())
            self.cut_vars.append(var)
            try:
                length = fmt_time(parse_time(cut["end"]) - parse_time(cut["start"]))
            except ValueError:
                length = "?"
            conf = cut.get("confidence", "中")
            ctk.CTkCheckBox(self.cut_list, text="", variable=var, width=24).grid(row=i, column=0, padx=6, pady=4)
            ctk.CTkLabel(self.cut_list, text=f"{cut['start']} 〜 {cut['end']}", font=self.font).grid(
                row=i, column=1, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=length, font=self.font).grid(row=i, column=2, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=cut.get("reason", ""), font=self.font, anchor="w",
                         justify="left", wraplength=430).grid(row=i, column=3, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=f" {conf} ", font=self.font_s, corner_radius=8, text_color="white",
                         fg_color=CONF_COLOR.get(conf, MUTED)).grid(row=i, column=4, padx=6)
            ctk.CTkButton(self.cut_list, text="▶ 見る", width=72, font=self.font,
                          command=lambda c=cut: self._preview(c)).grid(row=i, column=5, padx=6)
        if not self.plan.get("cuts"):
            ctk.CTkLabel(self.cut_list, text="消したほうがいい部分は見つかりませんでした。"
                         "このまま編集すると、字幕・チャプターなどが作られます。",
                         font=self.font).grid(row=1, column=0, columnspan=6, sticky="w", padx=6, pady=8)
        self.edit_btn.configure(state="disabled" if self.busy else "normal")
        self._update_summary()

    def _preview(self, cut: dict) -> None:
        """カットされる部分を、少し前から再生して確かめる（ffplay を使用。Esc か q で閉じる）"""
        video = find_video(self.job) if self.job else None
        if not video:
            return
        if not shutil.which("ffplay"):
            messagebox.showinfo("再生できません", "ffplay が見つかりません。ffmpeg を入れ直してください。")
            return
        try:
            start, end = parse_time(cut["start"]), parse_time(cut["end"])
        except ValueError:
            return
        begin = max(0.0, start - 3)          # 切れ目の前後も見えるように3秒前から
        length = min(end - begin + 3, 60)   # 長いカットは最初の1分だけ
        subprocess.Popen(["ffplay", "-hide_banner", "-loglevel", "error", "-autoexit",
                          "-window_title", f"カット候補 {cut['start']}〜{cut['end']}（Esc で閉じる）",
                          "-x", "960", "-y", "540", "-ss", f"{begin:.2f}", "-t", f"{length:.2f}", str(video)])

    def _apply_vars(self) -> None:
        if self.plan:
            for cut, var in zip(self.plan["cuts"], self.cut_vars):
                cut["enabled"] = bool(var.get())

    def _update_summary(self) -> None:
        if not self.plan:
            return
        self._apply_vars()
        tm = TimeMap(keep_segments(self.plan))
        on = sum(1 for v in self.cut_vars if v.get())
        self.cut_summary.configure(
            text=f"{fmt_time(self.plan['duration'])}  →  {fmt_time(tm.total)}"
                 f"（{fmt_time(self.plan['duration'] - tm.total)} 短くなります・{on} / {len(self.cut_vars)} か所を消す）")

    def _set_all(self, value: bool) -> None:
        for v in self.cut_vars:
            v.set(value)

    def _edit(self) -> None:
        if not self.job or not self.plan:
            return
        self._apply_vars()
        write_json(self.job / "plan.json", self.plan)
        job = self.job
        args = self._args()

        def run(log):
            step_edit(load_settings(), str(job), args, log=log)
            return "edit", "編集が終わりました。下のボタンから結果を確認できます"
        self._run_bg(run)

    # ---------- 設定タブ ----------
    def _build_settings(self, tab) -> None:
        page = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        page.pack(fill="both", expand=True)
        current = read_env(self.env_path)
        s = vars(load_settings())
        self.env_widgets: dict[str, object] = {}

        def section(title, hint):
            card = ctk.CTkFrame(page, fg_color=CARD, corner_radius=12)
            card.pack(fill="x", padx=4, pady=6)
            ctk.CTkLabel(card, text=title, font=self.font_step, anchor="w").pack(fill="x", padx=14, pady=(10, 0))
            ctk.CTkLabel(card, text=hint, font=self.font_s, text_color=MUTED, anchor="w",
                         justify="left").pack(fill="x", padx=14)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=(6, 12))
            inner.grid_columnconfigure(1, weight=1)
            return inner

        def row(parent, r, key, label, kind="text", choices=None, default="", note=""):
            ctk.CTkLabel(parent, text=label, font=self.font, anchor="w", width=190).grid(
                row=r, column=0, sticky="w", pady=5)
            value = current.get(key) or str(default or "")
            if kind == "choice":
                var = ctk.StringVar(value=value or choices[0])
                ctk.CTkOptionMenu(parent, values=choices, variable=var, font=self.font,
                                  dropdown_font=self.font).grid(row=r, column=1, sticky="w")
                self.env_widgets[key] = var
            else:
                e = ctk.CTkEntry(parent, font=self.font, show="•" if kind == "secret" else "",
                                 placeholder_text="ここに貼り付け" if kind == "secret" else "")
                if value:
                    e.insert(0, value)
                e.grid(row=r, column=1, sticky="ew")
                self.env_widgets[key] = e
                if kind == "secret":
                    ctk.CTkButton(parent, text="表示", width=56, font=self.font_s, fg_color="gray40",
                                  command=lambda w=e: w.configure(show="" if w.cget("show") else "•")
                                  ).grid(row=r, column=2, padx=(6, 0))
                    ctk.CTkButton(parent, text="キーを取得", width=90, font=self.font_s,
                                  command=lambda u=KEY_LINKS[key]: webbrowser.open(u)).grid(row=r, column=3, padx=(6, 0))
                elif kind == "folder":
                    ctk.CTkButton(parent, text="選ぶ", width=56, font=self.font_s,
                                  command=lambda w=e: self._pick_folder(w)).grid(row=r, column=2, padx=(6, 0))
            if note:
                ctk.CTkLabel(parent, text=note, font=self.font_s, text_color=MUTED, anchor="w").grid(
                    row=r + 1, column=1, columnspan=3, sticky="w")

        k = section("① AI の API キー", "使う AI のキーだけ入れれば OK です。「キーを取得」でそれぞれのサイトが開きます。\n"
                    "キーはこのパソコンの .env ファイルに保存され、分析を頼む AI の会社以外には送られません。")
        row(k, 0, "ANTHROPIC_API_KEY", "Claude（おすすめ）", "secret")
        row(k, 1, "OPENAI_API_KEY", "OpenAI", "secret")
        row(k, 2, "GEMINI_API_KEY", "Gemini", "secret")

        p = section("② パソコンの性能に合わせる", "遅いと感じたら変えてください。")
        row(p, 0, "WHISPER_MODEL", "文字起こしの精度", "choice", ["large-v3-turbo", "medium", "small", "base"],
            s["whisper_model"], "large-v3-turbo＝高精度（GPU 推奨）／ small＝速い（GPU が無い PC 向け）")
        row(p, 2, "WHISPER_DEVICE", "文字起こしに使う装置", "choice", ["auto", "cuda", "cpu"], s["whisper_device"],
            "auto のままで OK（NVIDIA の GPU があれば自動で使います）")
        row(p, 4, "HAISHIN_VIDEO_ENCODER", "動画の書き出し方式", "choice",
            ["libx264", "h264_nvenc", "h264_qsv", "h264_amf"], s["video_encoder"],
            "libx264＝どの PC でも可／h264_nvenc＝NVIDIA／h264_qsv＝Intel／h264_amf＝AMD（GPU を使うと速い）")

        g = ctk.CTkFrame(p, fg_color="transparent")
        g.grid(row=6, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        self.gpu_label = ctk.CTkLabel(g, text="GPU を確認中…", font=self.font, anchor="w", justify="left")
        self.gpu_label.pack(side="left")
        self.gpu_btn = ctk.CTkButton(g, text="GPU を使えるようにする（約1.3GB）", font=self.font_s,
                                     command=self._install_gpu)
        self.after(300, self._refresh_gpu)

        c = section("③ CapCut", "ふつうは空のままで OK（自動で見つけます）。見つからないときだけ保存先フォルダを選んでください。")
        row(c, 0, "CAPCUT_DRAFTS_DIR", "CapCut の保存先", "folder")

        a = section("④ 上級者向け", "新しい AI モデルが出たときに名前を書き換えます。わからなければそのままで OK です。")
        row(a, 0, "CLAUDE_MODEL", "Claude のモデル", default=s["claude_model"])
        row(a, 1, "OPENAI_MODEL", "OpenAI のモデル", default=s["openai_model"])
        row(a, 2, "GEMINI_MODEL", "Gemini のモデル", default=s["gemini_model"])
        row(a, 3, "HAISHIN_FRAMES", "AI に見せる画面の枚数", default=s["frames"],
            note="0 にすると画面を送らないぶん料金が安くなります")

        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.pack(fill="x", pady=(4, 6))
        ctk.CTkButton(bar, text="保存", font=self.font_h, height=46, width=170,
                      command=self._save_settings).pack(side="right", padx=6)
        self.saved_label = ctk.CTkLabel(bar, text="", font=self.font, text_color=OK)
        self.saved_label.pack(side="right", padx=10)

    def _refresh_gpu(self) -> None:
        self.gpu_btn.pack_forget()
        if not has_nvidia_gpu():
            self.gpu_label.configure(text="GPU: NVIDIA のグラフィックボードは見つかりませんでした。\n"
                                          "文字起こしは CPU で行います（正常です。遅いときは精度を small に）。")
        elif cuda_installed():
            self.gpu_label.configure(text=f"GPU: {gpu_name() or 'NVIDIA'} を使って文字起こしします ✔")
        else:
            self.gpu_label.configure(text=f"GPU: {gpu_name() or 'NVIDIA の GPU'} が見つかりました。\n"
                                          "GPU 用の部品を入れると、文字起こしが数倍速くなります。")
            self.gpu_btn.pack(side="left", padx=12)

    def _install_gpu(self) -> None:
        if not messagebox.askyesno("GPU を使えるようにする",
                                   "NVIDIA 公式の GPU 用部品（約1.3GB）をダウンロードします。\n"
                                   "回線によっては数分〜数十分かかります。続けますか？"):
            return

        def run(log):
            log("\n[GPU] GPU 用の部品をダウンロードします")
            install_cuda(log=log)
            return "info", "GPU 用の部品を入れました。次の文字起こしから GPU を使います"
        self._run_bg(run)

    def _pick_folder(self, entry) -> None:
        d = filedialog.askdirectory()
        if d:
            entry.delete(0, "end")
            entry.insert(0, d)

    def _save_settings(self) -> None:
        updates = {k: str(w.get()).strip() for k, w in self.env_widgets.items()}
        write_env(self.env_path, updates)
        for k, v in updates.items():  # 今動いているアプリにもすぐ反映
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        self._refresh_key_banner()
        self.saved_label.configure(text="✔ 保存しました")
        self.after(3000, lambda: self.saved_label.configure(text=""))


def main() -> None:
    prepare_environment()
    # exe / pythonw で起動すると標準出力が無いので、ログファイルに向ける（トラブル時の調査用）
    if sys.stdout is None or sys.stderr is None:
        log = open(app_dir() / "gui.log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    try:
        App().mainloop()
    except Exception:
        traceback.print_exc()
        messagebox.showerror("起動できませんでした", traceback.format_exc()[-1500:])
        raise


if __name__ == "__main__":
    main()
