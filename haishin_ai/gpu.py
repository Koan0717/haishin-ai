"""NVIDIA の GPU で文字起こしするための準備。
exe には GPU 用の部品（CUDA のライブラリ、約1.3GB）を入れていないので、
GPU がある PC だけ「設定」タブのボタンから追加でダウンロードできるようにする。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from .config import app_dir
from .utils import NO_WINDOW, ToolError

# faster-whisper（CTranslate2 4.x）が必要とする CUDA 12 / cuDNN 9 の部品。PyPI の公式配布物から DLL だけ取り出す
PACKAGES = [
    ("nvidia-cuda-runtime-cu12", "12.9.79"),
    ("nvidia-cublas-cu12", "12.9.1.4"),
    ("nvidia-cudnn-cu12", "9.28.1.4"),
]


def cuda_dir() -> Path:
    return app_dir() / "cuda"


def enable_cuda_dlls() -> None:
    """追加ダウンロードした GPU 用の部品を読み込めるようにする（起動時に呼ぶ）"""
    d = cuda_dir()
    if d.is_dir() and any(d.glob("*.dll")):
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(str(d))
            except OSError:
                pass


def has_nvidia_gpu() -> bool:
    """NVIDIA のドライバが入っていれば nvidia-smi が使える"""
    exe = shutil.which("nvidia-smi")
    if not exe and sys.platform == "win32":
        p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        exe = str(p) if p.exists() else None
    if not exe:
        return False
    try:
        out = subprocess.run([exe, "-L"], capture_output=True, text=True, timeout=10, **NO_WINDOW)
        return out.returncode == 0 and "GPU" in out.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def gpu_name() -> str:
    exe = shutil.which("nvidia-smi") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe")
    try:
        out = subprocess.run([exe, "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                             text=True, timeout=10, **NO_WINDOW)
        return out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def cuda_installed() -> bool:
    d = cuda_dir()
    return d.is_dir() and any(d.glob("cublas64_*.dll")) and any(d.glob("cudnn*64_*.dll"))


def _wheel_url(name: str, version: str) -> tuple[str, int]:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as r:
        data = json.load(r)
    for f in data["urls"]:
        if f["filename"].endswith("win_amd64.whl"):
            return f["url"], int(f["size"])
    raise ToolError(f"{name} {version} の Windows 用ファイルが見つかりません")


def install_cuda(log=print) -> None:
    """GPU 用の部品をダウンロードして、cuda フォルダに DLL を置く"""
    dest = cuda_dir()
    dest.mkdir(parents=True, exist_ok=True)
    for name, version in PACKAGES:
        url, size = _wheel_url(name, version)
        log(f"  {name} をダウンロード中（{size / 1e6:.0f}MB）...")
        tmp = dest / f"_{name}.download"
        try:
            with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as f:
                done, shown = 0, -1
                while True:
                    chunk = r.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    pct = int(done / size * 100) if size else 0
                    if pct // 10 > shown:
                        shown = pct // 10
                        log(f"    {pct}%")
            n = 0
            with zipfile.ZipFile(tmp) as z:
                for info in z.infolist():
                    if info.filename.lower().endswith(".dll"):
                        with z.open(info) as src, (dest / Path(info.filename).name).open("wb") as out:
                            shutil.copyfileobj(src, out)
                        n += 1
        except (OSError, zipfile.BadZipFile) as e:
            raise ToolError(f"GPU 用の部品のダウンロードに失敗しました（{e}）。ネット接続を確認して、もう一度押してください。") from e
        finally:
            tmp.unlink(missing_ok=True)
        log(f"    {n} 個の部品を取り出しました")
    enable_cuda_dlls()
    log("  GPU 用の部品を入れました。次の文字起こしから GPU を使います。")
