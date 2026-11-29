"""設定（.env から読み込み）"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv が無くても動くように
    def load_dotenv(*_a, **_k):
        return False


def app_dir() -> Path:
    """exe 版なら exe のあるフォルダ、そうでなければ今いるフォルダ"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def prepare_environment() -> None:
    """exe 版に同梱した ffmpeg / deno を使えるようにし、作業場所を exe の横にそろえる"""
    base = app_dir()
    os.chdir(base)
    tools = base / "tools"
    if tools.is_dir():
        os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")
    from .gpu import enable_cuda_dlls  # GPU 用の部品を追加済みなら読み込めるようにする
    enable_cuda_dlls()


def _default_capcut_dir() -> str:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return str(Path(local) / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft")
    return ""


@dataclass
class Settings:
    work_dir: Path = Path("work")
    provider: str = "claude"            # claude / openai / gemini / all / dummy
    claude_model: str = "claude-opus-5-5"
    openai_model: str = "gpt-5"
    gemini_model: str = "gemini-2.5-pro"
    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "auto"        # auto / cuda / cpu
    language: str = "ja"
    max_height: int = 1080              # ダウンロードする最大画質
    frames: int = 16                    # AI に見せる画面の枚数（0で無効）
    video_encoder: str = "libx264"      # NVIDIA なら h264_nvenc
    capcut_drafts_dir: str = field(default_factory=_default_capcut_dir)


def load_settings() -> Settings:
    load_dotenv(app_dir() / ".env")
    s = Settings()
    env = os.environ.get
    s.work_dir = Path(env("HAISHIN_WORK_DIR", str(s.work_dir)))
    s.provider = env("HAISHIN_PROVIDER", s.provider)
    s.claude_model = env("CLAUDE_MODEL", s.claude_model)
    s.openai_model = env("OPENAI_MODEL", s.openai_model)
    s.gemini_model = env("GEMINI_MODEL", s.gemini_model)
    s.whisper_model = env("WHISPER_MODEL", s.whisper_model)
    s.whisper_device = env("WHISPER_DEVICE", s.whisper_device)
    s.language = env("HAISHIN_LANGUAGE", s.language)
    s.max_height = int(env("HAISHIN_MAX_HEIGHT", s.max_height))
    s.frames = int(env("HAISHIN_FRAMES", s.frames))
    s.video_encoder = env("HAISHIN_VIDEO_ENCODER", s.video_encoder)
    s.capcut_drafts_dir = env("CAPCUT_DRAFTS_DIR", s.capcut_drafts_dir)
    return s
