"""exe を作るスクリプト（Windows で実行）。
  python build_exe.py
→ dist/HaishinAI/HaishinAI.exe ができる。GitHub Actions でも同じものを使う。"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COLLECT_ALL = [  # データファイルや DLL を持っているライブラリ
    "customtkinter", "faster_whisper", "ctranslate2", "onnxruntime", "av", "pycapcut",
    "yt_dlp", "yt_dlp_ejs", "chat_downloader", "pymediainfo", "tokenizers",
]
COLLECT_SUBMODULES = ["anthropic", "openai", "google.genai", "httpx", "pydantic"]
COPY_METADATA = ["anthropic", "openai", "google-genai", "yt-dlp", "faster-whisper", "customtkinter"]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):  # Windows の英語環境でも日本語を表示できるように
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
            "--name", "HaishinAI", "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build")]
    icon = ROOT / "assets" / "icon.ico"
    if icon.exists():
        args += ["--icon", str(icon), "--add-data", f"{icon}{os.pathsep}assets"]
    for m in COLLECT_ALL:
        args += ["--collect-all", m]
    for m in COLLECT_SUBMODULES:
        args += ["--collect-submodules", m]
    for m in COPY_METADATA:
        args += ["--copy-metadata", m]
    args.append(str(ROOT / "app.py"))
    subprocess.run(args, check=True, cwd=ROOT)

    out = ROOT / "dist" / "HaishinAI"
    shutil.copy2(ROOT / ".env.example", out / ".env.example")
    if not (out / ".env").exists():
        shutil.copy2(ROOT / ".env.example", out / ".env")
    shutil.copy2(ROOT / "README.md", out / "README.md")
    print(f"\nできました: {out / ('HaishinAI.exe' if sys.platform == 'win32' else 'HaishinAI')}")


if __name__ == "__main__":
    main()
