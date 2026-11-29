"""AI API の呼び出し（Claude / OpenAI / Gemini）。どれも JSON スキーマどおりの結果を返させる"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from .config import Settings
from .utils import ToolError

PROVIDERS = ("claude", "openai", "gemini")


def available_providers() -> list[str]:
    keys = {"claude": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
    found = [p for p, k in keys.items() if os.environ.get(k)]
    if "gemini" not in found and os.environ.get("GOOGLE_API_KEY"):
        found.append("gemini")
    return found


def _friendly(name: str, key: str, e: Exception) -> str:
    text = str(e)
    low = text.lower()
    if "api key not valid" in low or "invalid api key" in low or "incorrect api key" in low or " 401" in low:
        return f"{name} の API キーが正しくありません（設定の {key} を確認）"
    if "429" in low or "quota" in low or "rate limit" in low:
        return f"{name} API の利用上限に達しました。少し待つか、料金プランを確認してください。"
    if "connection" in low:
        return f"{name} API に接続できませんでした（ネット接続を確認）"
    return f"{name} API エラー: {text[:300]}"


def _b64(path: str) -> str:
    return base64.standard_b64encode(Path(path).read_bytes()).decode("ascii")


def generate_json(settings: Settings, provider: str, system: str, prompt: str,
                  schema: dict, images: list[dict]) -> dict:
    """images: [{"label": "0:12:00", "path": "...jpg"}]"""
    if provider == "claude":
        return _claude(settings, system, prompt, schema, images)
    if provider == "openai":
        return _openai(settings, system, prompt, schema, images)
    if provider == "gemini":
        return _gemini(settings, system, prompt, schema, images)
    raise ToolError(f"不明な AI: {provider}（claude / openai / gemini / all から選んでください）")


def _claude(settings, system, prompt, schema, images):
    import anthropic

    content: list[dict] = []
    for img in images:
        content.append({"type": "text", "text": f"画面 {img['label']} 時点:"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": _b64(img["path"])}})
    content.append({"type": "text", "text": prompt})

    client = anthropic.Anthropic()
    kwargs = dict(
        model=settings.claude_model,
        max_tokens=64000,
        system=system,
        thinking={"type": "adaptive"},
        output_config={"effort": "high",
                       "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": content}],
    )
    try:
        # 安全判定で断られたときに別モデルで自動再実行させる（サーバー側フォールバック）
        with client.beta.messages.stream(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise ToolError("Claude の API キーが正しくありません（.env の ANTHROPIC_API_KEY を確認）") from e
    except anthropic.RateLimitError as e:
        raise ToolError("Claude API の利用上限に達しました。少し待ってから再実行してください。") from e
    except anthropic.APIStatusError as e:
        raise ToolError(f"Claude API エラー ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ToolError("Claude API に接続できませんでした（ネット接続を確認）") from e

    if msg.stop_reason == "refusal":
        raise ToolError("Claude がこの内容の分析を断りました。別の AI（--ai openai など）を試してください。")
    if msg.stop_reason == "max_tokens":
        raise ToolError("Claude の出力が長すぎて途中で切れました。")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    return json.loads(text)


def _openai(settings, system, prompt, schema, images):
    from openai import OpenAI

    content: list[dict] = []
    for img in images:
        content.append({"type": "input_text", "text": f"画面 {img['label']} 時点:"})
        content.append({"type": "input_image", "image_url": f"data:image/jpeg;base64,{_b64(img['path'])}"})
    content.append({"type": "input_text", "text": prompt})
    client = OpenAI()
    try:
        resp = client.responses.create(
            model=settings.openai_model,
            instructions=system,
            input=[{"role": "user", "content": content}],
            text={"format": {"type": "json_schema", "name": "stream_analysis",
                             "schema": schema, "strict": True}},
        )
    except Exception as e:
        raise ToolError(_friendly("OpenAI", "OPENAI_API_KEY", e)) from e
    return json.loads(resp.output_text)


def _gemini(settings, system, prompt, schema, images):
    from google import genai
    from google.genai import types

    parts: list = []
    for img in images:
        parts.append(f"画面 {img['label']} 時点:")
        parts.append(types.Part.from_bytes(data=Path(img["path"]).read_bytes(), mime_type="image/jpeg"))
    parts.append(prompt)
    client = genai.Client()  # 変数に持っておかないと途中で接続が閉じられる
    try:
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=parts,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema,
            ),
        )
    except Exception as e:
        raise ToolError(_friendly("Gemini", "GEMINI_API_KEY", e)) from e
    return json.loads(resp.text)
