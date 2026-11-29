"""GUI 版（gui.bat から起動）
  実行タブ      : URL を貼って開始。進み具合とログが見える
  カットの確認  : AI のカット案を1つずつオン/オフしてから編集できる
  設定タブ      : API キーやモデルを画面から保存（.env に書き込む）
"""
from __future__ import annotations

import os
import queue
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

from .cli import step_analyze, step_edit
from .config import load_settings
from .fetch import find_video
from .plan import TimeMap, keep_segments
from .utils import ToolError, fmt_time, parse_time, read_json, write_json

ENV_PATH = Path.cwd() / ".env"
AI_CHOICES = {"Claude": "claude", "OpenAI": "openai", "Gemini": "gemini",
              "全部で比較": "all", "AIなし（無料の簡易分析）": "offline"}
FONT_FAMILY = "Yu Gothic UI" if sys.platform == "win32" else "Noto Sans CJK JP"

ENV_FIELDS = [  # (キー, 表示名, 種類, 選択肢)
    ("ANTHROPIC_API_KEY", "Claude の API キー", "secret", None),
    ("OPENAI_API_KEY", "OpenAI の API キー", "secret", None),
    ("GEMINI_API_KEY", "Gemini の API キー", "secret", None),
    ("CLAUDE_MODEL", "Claude のモデル", "text", None),
    ("OPENAI_MODEL", "OpenAI のモデル", "text", None),
    ("GEMINI_MODEL", "Gemini のモデル", "text", None),
    ("WHISPER_MODEL", "文字起こしの精度", "choice", ["large-v3-turbo", "medium", "small", "base"]),
    ("WHISPER_DEVICE", "文字起こしに使う装置", "choice", ["auto", "cuda", "cpu"]),
    ("HAISHIN_VIDEO_ENCODER", "書き出し方式", "choice", ["libx264", "h264_nvenc", "h264_qsv", "h264_amf"]),
    ("HAISHIN_FRAMES", "AI に見せる画面の枚数", "text", None),
    ("CAPCUT_DRAFTS_DIR", "CapCut の保存先（空なら自動）", "folder", None),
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


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("system")
        self.title("配信AI - アーカイブ自動分析＆編集")
        self.geometry("980x760")
        self.minsize(820, 620)
        self.font = ctk.CTkFont(family=FONT_FAMILY, size=14)
        self.font_b = ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold")
        self.font_h = ctk.CTkFont(family=FONT_FAMILY, size=20, weight="bold")
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.job: Path | None = None
        self.plan: dict | None = None
        self.cut_vars: list[ctk.BooleanVar] = []

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=12)
        for name in ("実行", "カットの確認", "設定"):
            self.tabs.add(name)
            self.tabs._segmented_button._buttons_dict[name].configure(font=self.font_b)
        self._build_run(self.tabs.tab("実行"))
        self._build_cuts(self.tabs.tab("カットの確認"))
        self._build_settings(self.tabs.tab("設定"))
        self.after(100, self._poll)
        if not any(read_env(ENV_PATH).get(k) for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")):
            self._log("はじめに「設定」タブで、使う AI の API キーを入れて保存してください。\n"
                      "（キーが無くても「AIなし（無料の簡易分析）」なら試せます）\n")

    # ---------- 実行タブ ----------
    def _build_run(self, tab) -> None:
        tab.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(tab, text="動画の URL（YouTube / Twitch）またはファイル", font=self.font_b,
                     anchor="w").grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.grid(row=1, column=0, sticky="ew", padx=8)
        row.grid_columnconfigure(0, weight=1)
        self.src = ctk.CTkEntry(row, font=self.font, height=38,
                                placeholder_text="https://www.youtube.com/watch?v=...")
        self.src.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(row, text="ファイルを選ぶ", font=self.font, width=130, height=38,
                      command=self._pick_file).grid(row=0, column=1, padx=(8, 0))

        opt = ctk.CTkFrame(tab)
        opt.grid(row=2, column=0, sticky="ew", padx=8, pady=10)
        for c in range(4):
            opt.grid_columnconfigure(c, weight=1)
        default_ai = next((k for k, v in AI_CHOICES.items() if v == load_settings().provider), "Claude")
        self.ai = ctk.StringVar(value=default_ai)
        self._labeled(opt, 0, 0, "使う AI", ctk.CTkOptionMenu(
            opt, values=list(AI_CHOICES), variable=self.ai, font=self.font, dropdown_font=self.font))
        self.mode = ctk.StringVar(value="分析だけ（カットを確認してから編集）")
        self._labeled(opt, 0, 1, "やること", ctk.CTkOptionMenu(
            opt, values=["分析だけ（カットを確認してから編集）", "全部おまかせ（分析→編集）"],
            variable=self.mode, font=self.font, dropdown_font=self.font))
        self.conf = ctk.StringVar(value="中")
        self._labeled(opt, 0, 2, "採用するカットの確信度", ctk.CTkSegmentedButton(
            opt, values=["高", "中", "低"], variable=self.conf, font=self.font))
        self.silence = ctk.CTkEntry(opt, font=self.font, width=80, placeholder_text="0")
        self._labeled(opt, 0, 3, "無音を自動カット（秒・0で無効）", self.silence)
        self.do_render = ctk.BooleanVar(value=True)
        self.do_capcut = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(opt, text="編集済み mp4 を書き出す", variable=self.do_render,
                        font=self.font).grid(row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 10))
        ctk.CTkCheckBox(opt, text="CapCut のプロジェクトを作る", variable=self.do_capcut,
                        font=self.font).grid(row=2, column=2, columnspan=2, sticky="w", padx=10, pady=(4, 10))

        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=3, column=0, sticky="ew", padx=8)
        bar.grid_columnconfigure(1, weight=1)
        self.start_btn = ctk.CTkButton(bar, text="開始", font=self.font_h, height=46, width=160,
                                       command=self._start)
        self.start_btn.grid(row=0, column=0)
        self.status = ctk.CTkLabel(bar, text="待機中", font=self.font, anchor="w")
        self.status.grid(row=0, column=1, sticky="ew", padx=12)
        self.report_btn = ctk.CTkButton(bar, text="レポートを開く", font=self.font, state="disabled",
                                        command=lambda: self.job and open_path(self.job / "report.html"))
        self.report_btn.grid(row=0, column=2, padx=4)
        self.folder_btn = ctk.CTkButton(bar, text="結果フォルダ", font=self.font, state="disabled",
                                        command=self._open_output)
        self.folder_btn.grid(row=0, column=3, padx=4)
        self.progress = ctk.CTkProgressBar(tab, mode="indeterminate")
        self.progress.grid(row=4, column=0, sticky="ew", padx=8, pady=8)
        self.progress.set(0)

        tab.grid_rowconfigure(5, weight=1)
        self.logbox = ctk.CTkTextbox(tab, font=ctk.CTkFont(family=FONT_FAMILY, size=13), wrap="word")
        self.logbox.grid(row=5, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self.logbox.configure(state="disabled")

    def _labeled(self, parent, row, col, label, widget) -> None:
        ctk.CTkLabel(parent, text=label, font=self.font, anchor="w").grid(
            row=row, column=col, sticky="w", padx=10, pady=(10, 0))
        widget.grid(row=row + 1, column=col, sticky="w", padx=10, pady=(2, 6))

    def _pick_file(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("動画", "*.mp4 *.mkv *.mov *.flv *.webm"), ("すべて", "*.*")])
        if path:
            self.src.delete(0, "end")
            self.src.insert(0, path)

    def _open_output(self) -> None:
        if self.job:
            out = self.job / "output"
            open_path(out if out.exists() else self.job)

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
            messagebox.showinfo("URL がありません", "動画の URL を貼るか、ファイルを選んでください。")
            return
        full = self.mode.get().startswith("全部")
        self._run_bg(lambda log: self._job_analyze(src, full, log))

    def _job_analyze(self, src: str, full: bool, log):
        settings = load_settings()
        args = self._args()
        job = step_analyze(settings, src, args, log=log)
        self.q.put(("job", job))
        if full:
            step_edit(settings, str(job), args, log=log)
            return "編集まで完了しました"
        self.q.put(("show_cuts", None))
        return "分析が終わりました。「カットの確認」タブでカットを選んで編集してください"

    # ---------- 共通：裏で動かす ----------
    def _run_bg(self, fn) -> None:
        if self.busy:
            return
        self.busy = True
        self.start_btn.configure(state="disabled")
        self.edit_btn.configure(state="disabled")
        self.progress.configure(mode="indeterminate")
        self.progress.start()
        self.status.configure(text="処理中…（長い配信は時間がかかります。ウィンドウは閉じないでください）")
        self.tabs.set("実行")

        def worker():
            try:
                msg = fn(lambda m: self.q.put(("log", m)))
                self.q.put(("done", msg))
            except ToolError as e:
                self.q.put(("error", str(e)))
            except Exception as e:  # 想定外のエラーも画面に出す
                self.q.put(("log", traceback.format_exc()))
                self.q.put(("error", f"想定外のエラー: {type(e).__name__}: {e}"))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self._log(val + "\n")
                    line = val.strip().splitlines()[0] if val.strip() else ""
                    if line.startswith("["):
                        self.status.configure(text=line)
                elif kind == "job":
                    self.job = val
                    self.report_btn.configure(state="normal")
                    self.folder_btn.configure(state="normal")
                elif kind == "show_cuts":
                    self._load_plan()
                    self.tabs.set("カットの確認")
                elif kind in ("done", "error"):
                    self.busy = False
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                    self.progress.set(1 if kind == "done" else 0)
                    self.start_btn.configure(state="normal")
                    self.edit_btn.configure(state="normal" if self.plan else "disabled")
                    self.status.configure(text=val if kind == "done" else "エラーで止まりました")
                    if kind == "error":
                        self._log(f"\nエラー: {val}\n")
                        messagebox.showerror("エラー", val)
                    elif self.job and (self.job / "output").exists():
                        self._load_plan()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _log(self, text: str) -> None:
        self.logbox.configure(state="normal")
        self.logbox.insert("end", text)
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    # ---------- カットの確認タブ ----------
    def _build_cuts(self, tab) -> None:
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)
        self.cut_title = ctk.CTkLabel(tab, text="まだ分析していません。「実行」タブで分析してください。",
                                      font=self.font_b, anchor="w")
        self.cut_title.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 0))
        self.cut_summary = ctk.CTkLabel(tab, text="", font=self.font, anchor="w")
        self.cut_summary.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 6))
        self.cut_list = ctk.CTkScrollableFrame(tab)
        self.cut_list.grid(row=2, column=0, sticky="nsew", padx=8)
        self.cut_list.grid_columnconfigure(3, weight=1)
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=3, column=0, sticky="ew", padx=8, pady=8)
        ctk.CTkButton(bar, text="全部オン", font=self.font, width=100,
                      command=lambda: self._set_all(True)).pack(side="left")
        ctk.CTkButton(bar, text="全部オフ", font=self.font, width=100,
                      command=lambda: self._set_all(False)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="別の動画を開く", font=self.font, width=130, fg_color="gray40",
                      command=self._open_job).pack(side="left")
        self.edit_btn = ctk.CTkButton(bar, text="この内容で編集する", font=self.font_h, height=44,
                                      state="disabled", command=self._edit)
        self.edit_btn.pack(side="right")

    def _open_job(self) -> None:
        d = filedialog.askdirectory(title="work フォルダの中の動画フォルダを選んでください",
                                    initialdir=str(load_settings().work_dir.resolve()))
        if d and (Path(d) / "plan.json").exists():
            self.job = Path(d)
            self.report_btn.configure(state="normal")
            self.folder_btn.configure(state="normal")
            self._load_plan()
        elif d:
            messagebox.showwarning("plan.json がありません", "このフォルダはまだ分析されていません。")

    def _load_plan(self) -> None:
        if not self.job or not (self.job / "plan.json").exists():
            return
        self.plan = read_json(self.job / "plan.json")
        meta = read_json(self.job / "meta.json") if (self.job / "meta.json").exists() else {}
        self.cut_title.configure(text=f"{meta.get('title', self.job.name)}")
        for w in self.cut_list.winfo_children():
            w.destroy()
        self.cut_vars = []
        heads = ["使う", "区間", "長さ", "理由", "確信度", "確認"]
        for c, h in enumerate(heads):
            ctk.CTkLabel(self.cut_list, text=h, font=self.font_b).grid(row=0, column=c, sticky="w", padx=6)
        for i, cut in enumerate(self.plan.get("cuts", []), 1):
            var = ctk.BooleanVar(value=cut.get("enabled", True))
            var.trace_add("write", lambda *_: self._update_summary())
            self.cut_vars.append(var)
            try:
                length = fmt_time(parse_time(cut["end"]) - parse_time(cut["start"]))
            except ValueError:
                length = "?"
            ctk.CTkCheckBox(self.cut_list, text="", variable=var, width=24).grid(row=i, column=0, padx=6, pady=3)
            ctk.CTkLabel(self.cut_list, text=f"{cut['start']} 〜 {cut['end']}", font=self.font).grid(
                row=i, column=1, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=length, font=self.font).grid(row=i, column=2, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=cut.get("reason", ""), font=self.font, anchor="w",
                         justify="left", wraplength=480).grid(row=i, column=3, sticky="w", padx=6)
            ctk.CTkLabel(self.cut_list, text=cut.get("confidence", ""), font=self.font).grid(
                row=i, column=4, padx=6)
            ctk.CTkButton(self.cut_list, text="▶ 見る", width=70, font=self.font,
                          command=lambda c=cut: self._preview(c)).grid(row=i, column=5, padx=6)
        if not self.plan.get("cuts"):
            ctk.CTkLabel(self.cut_list, text="カット案はありません（そのまま字幕・チャプターだけ作れます）",
                         font=self.font).grid(row=1, column=0, columnspan=6, sticky="w", padx=6, pady=8)
        self.edit_btn.configure(state="disabled" if self.busy else "normal")
        self._update_summary()

    def _preview(self, cut: dict) -> None:
        """カットされる部分を、少し前から再生して確かめる（ffplay を使用。Esc か q で閉じる）"""
        video = find_video(self.job) if self.job else None
        if not video:
            return
        if not shutil.which("ffplay"):
            messagebox.showinfo("再生できません", "ffplay が見つかりません。setup.bat で ffmpeg を入れ直してください。")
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
            text=f"元の長さ {fmt_time(self.plan['duration'])} → 編集後 {fmt_time(tm.total)}"
                 f"（カット {on} / {len(self.cut_vars)} か所を使用）")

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
            return "編集が終わりました。「結果フォルダ」から確認できます"
        self._run_bg(run)

    # ---------- 設定タブ ----------
    def _build_settings(self, tab) -> None:
        frame = ctk.CTkScrollableFrame(tab)
        frame.pack(fill="both", expand=True, padx=8, pady=8)
        frame.grid_columnconfigure(1, weight=1)
        current = read_env(ENV_PATH)
        defaults = vars(load_settings())
        default_map = {"CLAUDE_MODEL": "claude_model", "OPENAI_MODEL": "openai_model",
                       "GEMINI_MODEL": "gemini_model", "WHISPER_MODEL": "whisper_model",
                       "WHISPER_DEVICE": "whisper_device", "HAISHIN_VIDEO_ENCODER": "video_encoder",
                       "HAISHIN_FRAMES": "frames"}
        self.env_widgets: dict[str, object] = {}
        for r, (key, label, kind, choices) in enumerate(ENV_FIELDS):
            ctk.CTkLabel(frame, text=label, font=self.font, anchor="w").grid(
                row=r, column=0, sticky="w", padx=8, pady=6)
            value = current.get(key) or str(defaults.get(default_map.get(key, ""), "") or "")
            if kind == "choice":
                var = ctk.StringVar(value=value or choices[0])
                w = ctk.CTkOptionMenu(frame, values=choices, variable=var, font=self.font, dropdown_font=self.font)
                w.grid(row=r, column=1, sticky="w", padx=8)
                self.env_widgets[key] = var
                continue
            entry = ctk.CTkEntry(frame, font=self.font, show="•" if kind == "secret" else "")
            entry.insert(0, value)
            entry.grid(row=r, column=1, sticky="ew", padx=8)
            self.env_widgets[key] = entry
            if kind == "folder":
                ctk.CTkButton(frame, text="選ぶ", width=60, font=self.font,
                              command=lambda e=entry: self._pick_folder(e)).grid(row=r, column=2, padx=4)
            elif kind == "secret":
                ctk.CTkButton(frame, text="表示", width=60, font=self.font,
                              command=lambda e=entry: e.configure(show="" if e.cget("show") else "•")
                              ).grid(row=r, column=2, padx=4)
        note = ("ヒント: NVIDIA の GPU がある PC は「書き出し方式」を h264_nvenc にすると速くなります。\n"
                "GPU が無い PC で長い配信を処理するなら「文字起こしの精度」を small にすると速くなります。")
        ctk.CTkLabel(frame, text=note, font=self.font, justify="left", anchor="w").grid(
            row=len(ENV_FIELDS), column=0, columnspan=3, sticky="w", padx=8, pady=12)
        ctk.CTkButton(tab, text="保存", font=self.font_h, height=44, width=160,
                      command=self._save_settings).pack(side="right", padx=8, pady=(0, 8))

    def _pick_folder(self, entry) -> None:
        d = filedialog.askdirectory()
        if d:
            entry.delete(0, "end")
            entry.insert(0, d)

    def _save_settings(self) -> None:
        updates = {k: (w.get() if hasattr(w, "get") else "").strip() for k, w in self.env_widgets.items()}
        write_env(ENV_PATH, updates)
        for k, v in updates.items():  # 今動いているアプリにもすぐ反映
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        messagebox.showinfo("保存しました", f"設定を保存しました\n{ENV_PATH}")


def main() -> None:
    # pythonw で起動すると標準出力が無いので、ログファイルに向ける（トラブル時の調査用）
    if sys.stdout is None or sys.stderr is None:
        log = open(Path.cwd() / "gui.log", "w", encoding="utf-8", buffering=1)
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
