import base64
import os
import re
import time
import uuid
from typing import Any, Dict

import httpx

from .resilience import record_span


def clean_speech_text(raw: str) -> str:
    """Strips Markdown syntax so TTS speaks clean, natural Mandarin sentences."""
    s = re.sub(r"[*`#>\[\]]+", "", raw or "")
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:260]


async def synthesize_voice_reply(text: str) -> Dict[str, Any]:
    """
    Production Voice AI TTS Gateway:
    - If DashScope API key is configured, tries Qwen-TTS / CosyVoice compatible synthesis (fast <500ms);
    - Otherwise returns clean speech-ready text with browser Web Speech Neural TTS directive (0 latency, ¥0 cost).
    """
    t0 = time.perf_counter()
    speech_text = clean_speech_text(text)
    api_key = os.getenv("DASHSCOPE_API_KEY", "") or os.getenv("BACKUP_LLM_API_KEY", "") or os.getenv("EMBED_API_KEY", "")

    if api_key and os.getenv("ENABLE_CLOUD_TTS", "false").lower() == "true":
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.post(
                    "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"model": "qwen-tts", "input": {"text": speech_text, "voice": "Cherry"}},
                )
                if r.status_code == 200:
                    data = r.json()
                    audio_url = (((data.get("output") or {}).get("audio") or {}).get("url")) or ""
                    if audio_url:
                        ms = round((time.perf_counter() - t0) * 1000, 1)
                        record_span(f"tts-{uuid.uuid4().hex[:8]}", "/api/voice/tts", "DashScope-QwenTTS", "OK", ms, detail=f"云端语音合成 {len(speech_text)} 字")
                        return {"ok": True, "engine": "cloud-qwen-tts", "audio_url": audio_url, "speech_text": speech_text, "latency_ms": ms}
        except Exception:
            pass

    ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "ok": True,
        "engine": "browser-neural-tts",
        "audio_url": "",
        "speech_text": speech_text,
        "latency_ms": ms,
    }
