import re
from typing import Tuple

from .llm_client import chat_completion

LANG_LABELS = {
    "zh": "中文",
    "en": "English",
    "ja": "日本語",
    "es": "Español",
}


def detect_language(text: str) -> str:
    """Fast zero-latency language detector for zh / en / ja / es."""
    s = (text or "").strip()
    if not s:
        return "zh"
    # Japanese Hiragana / Katakana
    if re.search(r"[\u3040-\u309F\u30A0-\u30FF]", s):
        return "ja"
    cjk_cnt = len(re.findall(r"[\u4E00-\u9FFF]", s))
    latin_cnt = len(re.findall(r"[A-Za-z]", s))
    if cjk_cnt >= 2:
        return "zh"
    if latin_cnt >= 6 and cjk_cnt == 0:
        low = s.lower()
        if any(w in low for w in ["hola", "precio", "pedido", "garantía", "factura", "soporte", "por favor", "equipo", "falla"]):
            return "es"
        return "en"
    return "zh"


async def translate_text(text: str, target_lang: str, source_lang: str = "auto") -> Tuple[str, str]:
    """
    Real-time commercial translation powered by DeepSeek V4.1 Flash with deterministic fallback.
    Preserves product SKUs (INV-75K-PRO, SP-FAN-24V-HD), order numbers (ORD-2026-08914), and exact prices/specs.
    """
    src = (text or "").strip()
    if not src:
        return "", "noop"
    if source_lang == target_lang and target_lang != "auto":
        return src, "same_lang"

    target_name = LANG_LABELS.get(target_lang, "English")
    sys_prompt = (
        f"你是星枢智控（Aether Controls）资深出海工业品与商业客服专业翻译官。"
        f"请将用户输入精准、自然地翻译为 {target_name}。"
        "硬性规则：1）完整保留所有设备型号、备件编码、订单号、故障码、货币数字与工程单位（如 INV-75K-PRO、ORD-2026-08914、E08、SP-FAN-24V-HD、¥18,500、18.0 N·m）；"
        "2）保持礼貌、清晰、专业的商业服务语气；3）只输出翻译后的正文，不要附加任何解释或前缀。"
    )
    llm_out, _, engine = await chat_completion(
        system_prompt=sys_prompt,
        user_prompt=src,
        trace_route=f"i18n/translate-{target_lang}",
    )
    if llm_out and llm_out.strip():
        return llm_out.strip(), engine

    # Deterministic fallback when LLM key is unavailable
    if target_lang == "zh":
        return f"【多语言自动译文（原文 {LANG_LABELS.get(source_lang, source_lang)}）】{src}", "fallback"
    if target_lang == "en":
        return f"[Aether Global Support] {src}", "fallback"
    if target_lang == "ja":
        return f"【Aether グローバルサポート】{src}", "fallback"
    return src, "fallback"
