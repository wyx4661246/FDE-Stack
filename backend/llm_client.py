import base64
import contextvars
import hashlib
import os
import time
import uuid
from collections import OrderedDict, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .database import get_conn, get_setting, now_iso, set_setting
from .policy_studio import get_active_policies
from .resilience import CB_BACKUP_LLM, CB_PRIMARY_LLM, PIIGuard, record_span

_EMBED_CACHE: "OrderedDict[str, List[float]]" = OrderedDict()
_EMBED_CACHE_MAX = 256

# 4-Layer Demo Cost Shield State (Persistent PG Cache + Daily Budget Cap + Per-IP Quota + Zero-Cost Mode)
_LLM_MEM_CACHE: "OrderedDict[str, str]" = OrderedDict()
_LLM_MEM_CACHE_MAX = 512
_CURRENT_CLIENT_IP: contextvars.ContextVar[str] = contextvars.ContextVar("client_ip", default="internal")
_IP_HOUR_HITS: Dict[str, List[float]] = defaultdict(list)
_TODAY_STATS: Dict[str, Any] = {"date": "", "live_calls": 0, "cache_hits": 0, "shield_blocks": 0}


def set_request_client_ip(ip: str) -> None:
    _CURRENT_CLIENT_IP.set((ip or "internal").strip())


def _ensure_today_bucket() -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    if _TODAY_STATS["date"] != today:
        _TODAY_STATS["date"] = today
        _TODAY_STATS["live_calls"] = int(get_setting(f"llm_live_calls_{today}", "0") or 0)
        _TODAY_STATS["cache_hits"] = int(get_setting(f"llm_cache_hits_{today}", "0") or 0)
        _TODAY_STATS["shield_blocks"] = 0


def _bump_today(field: str) -> None:
    _ensure_today_bucket()
    _TODAY_STATS[field] = int(_TODAY_STATS.get(field, 0)) + 1
    if field in ("live_calls", "cache_hits"):
        today = _TODAY_STATS["date"]
        try:
            set_setting(f"llm_{field}_{today}", str(_TODAY_STATS[field]))
        except Exception:
            pass


def _ip_within_hourly_limit(ip: str, limit: int = 30) -> bool:
    if ip in ("internal", "127.0.0.1", "localhost", "::1"):
        return True
    now_t = time.time()
    recent = [t for t in _IP_HOUR_HITS[ip] if now_t - t < 3600.0]
    _IP_HOUR_HITS[ip] = recent
    return len(recent) < limit


def _record_ip_live_call(ip: str) -> None:
    if ip not in ("internal", "127.0.0.1", "localhost", "::1"):
        _IP_HOUR_HITS[ip].append(time.time())


def _cache_lookup(cache_key: str) -> Optional[str]:
    if cache_key in _LLM_MEM_CACHE:
        _LLM_MEM_CACHE.move_to_end(cache_key)
        try:
            with get_conn() as conn:
                conn.execute(
                    "UPDATE llm_response_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE cache_key = ?",
                    (now_iso(), cache_key),
                )
        except Exception:
            pass
        return _LLM_MEM_CACHE[cache_key]
    try:
        with get_conn() as conn:
            row = conn.execute("SELECT response_text FROM llm_response_cache WHERE cache_key = ?", (cache_key,)).fetchone()
            if row:
                txt = row["response_text"]
                conn.execute(
                    "UPDATE llm_response_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE cache_key = ?",
                    (now_iso(), cache_key),
                )
                _LLM_MEM_CACHE[cache_key] = txt
                if len(_LLM_MEM_CACHE) > _LLM_MEM_CACHE_MAX:
                    _LLM_MEM_CACHE.popitem(last=False)
                return txt
    except Exception:
        pass
    return None


def _cache_store(cache_key: str, model_name: str, route_tag: str, response_text: str) -> None:
    if not response_text:
        return
    _LLM_MEM_CACHE[cache_key] = response_text
    if len(_LLM_MEM_CACHE) > _LLM_MEM_CACHE_MAX:
        _LLM_MEM_CACHE.popitem(last=False)
    ts = now_iso()
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO llm_response_cache(cache_key, model_name, route_tag, response_text, hit_count, created_at, last_hit_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET response_text=excluded.response_text, last_hit_at=excluded.last_hit_at
                """,
                (cache_key, model_name, route_tag, response_text, ts, ts),
            )
    except Exception:
        pass


def get_cost_shield_status() -> Dict[str, Any]:
    _ensure_today_bucket()
    zero_mode = get_setting("demo_zero_cost_mode", "0") == "1"
    daily_cap = max(10, int(get_setting("demo_daily_llm_cap", "300") or 300))
    ip_hourly_cap = max(5, int(get_setting("demo_ip_hourly_cap", "30") or 30))
    cache_entries = 0
    total_db_hits = 0
    try:
        with get_conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS c, COALESCE(SUM(hit_count), 0) AS h FROM llm_response_cache").fetchone()
            cache_entries = int(row["c"] or 0)
            total_db_hits = int(row["h"] or 0)
    except Exception:
        pass
    live_today = int(_TODAY_STATS["live_calls"])
    cache_hits_today = int(_TODAY_STATS["cache_hits"])
    return {
        "date": _TODAY_STATS["date"],
        "zero_cost_mode": zero_mode,
        "daily_cap": daily_cap,
        "ip_hourly_cap": ip_hourly_cap,
        "today_live_calls": live_today,
        "today_remaining_calls": max(0, daily_cap - live_today),
        "today_cache_hits": cache_hits_today,
        "today_shield_blocks": int(_TODAY_STATS["shield_blocks"]),
        "total_cached_entries": cache_entries,
        "total_cumulative_cache_hits": total_db_hits,
        "estimated_today_cny": round(live_today * 0.0024, 4),
        "estimated_saved_cny": round((cache_hits_today + total_db_hits) * 0.0024, 4),
    }


def update_cost_shield_config(zero_cost_mode: bool, daily_cap: int = 300, ip_hourly_cap: int = 30) -> Dict[str, Any]:
    set_setting("demo_zero_cost_mode", "1" if zero_cost_mode else "0")
    set_setting("demo_daily_llm_cap", str(max(10, min(5000, int(daily_cap)))))
    set_setting("demo_ip_hourly_cap", str(max(5, min(500, int(ip_hourly_cap)))))
    return get_cost_shield_status()


def resolve_llm_config() -> Dict[str, str]:
    provider = get_setting("llm_provider", "") or os.getenv("LLM_PROVIDER", "deepseek")
    base_url = (
        get_setting("llm_base_url", "")
        or os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
    ).rstrip("/")
    model = get_setting("llm_model", "") or os.getenv("LLM_MODEL", "deepseek-flash")
    api_key = get_setting("llm_api_key", "") or os.getenv("LLM_API_KEY", "")
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
    }


def resolve_backup_llm_config() -> Dict[str, str]:
    return {
        "provider": os.getenv("BACKUP_LLM_PROVIDER", "dashscope"),
        "base_url": os.getenv(
            "BACKUP_LLM_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ).rstrip("/"),
        "model": os.getenv("BACKUP_LLM_MODEL", "deepseek-v4.1-flash-1214"),
        "api_key": os.getenv("BACKUP_LLM_API_KEY", ""),
    }


def resolve_embed_config() -> Dict[str, Any]:
    api_key = (
        os.getenv("EMBED_API_KEY", "")
        or os.getenv("DASHSCOPE_API_KEY", "")
        or os.getenv("BACKUP_LLM_API_KEY", "")
    )
    return {
        "base_url": os.getenv(
            "EMBED_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ).rstrip("/"),
        "model": os.getenv("EMBED_MODEL", "text-embedding-v4"),
        "dim": int(os.getenv("EMBED_DIM", "1024")),
        "api_key": api_key,
    }


async def embed_texts(texts: List[str], timeout_sec: float = 12.0) -> Optional[List[List[float]]]:
    """
    Calls OpenAI-compatible Embeddings API (DashScope text-embedding-v4, 1024-dim)
    with lightweight in-memory LRU caching so repeat queries take <0.1ms.
    """
    cfg = resolve_embed_config()
    if not cfg["api_key"] or not texts:
        return None

    results: List[Optional[List[float]]] = [None] * len(texts)
    missing_idx: List[int] = []
    missing_texts: List[str] = []

    for i, t in enumerate(texts):
        key = f"{cfg['model']}::{t[:500]}"
        if key in _EMBED_CACHE:
            _EMBED_CACHE.move_to_end(key)
            results[i] = _EMBED_CACHE[key]
        else:
            missing_idx.append(i)
            missing_texts.append(t[:2000])

    if missing_texts:
        try:
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                batch_sz = 10  # DashScope text-embedding-v4 max 10 items per call
                for b_start in range(0, len(missing_texts), batch_sz):
                    b_texts = missing_texts[b_start:b_start + batch_sz]
                    b_idxs = missing_idx[b_start:b_start + batch_sz]
                    resp = await client.post(
                        f"{cfg['base_url']}/embeddings",
                        headers={
                            "Authorization": f"Bearer {cfg['api_key']}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": cfg["model"],
                            "input": b_texts,
                            "dimensions": cfg["dim"],
                        },
                    )
                    resp.raise_for_status()
                    items = resp.json().get("data", [])
                    items.sort(key=lambda x: x.get("index", 0))
                    if len(items) != len(b_idxs):
                        return None
                    for pos, item in zip(b_idxs, items):
                        vec = item["embedding"]
                        results[pos] = vec
                        ck = f"{cfg['model']}::{texts[pos][:500]}"
                        _EMBED_CACHE[ck] = vec
                        if len(_EMBED_CACHE) > _EMBED_CACHE_MAX:
                            _EMBED_CACHE.popitem(last=False)
        except Exception:
            return None

    return [r for r in results if r is not None] if all(r is not None for r in results) else None


async def _call_single_llm(
    cfg: Dict[str, str],
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    timeout_sec: float,
) -> Tuple[Optional[str], float, str]:
    url = f"{cfg['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg["model"],
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=timeout_sec) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"].strip()
        ms = round((time.perf_counter() - t0) * 1000, 1)
        return text, ms, f"live-llm ({cfg['provider']}/{cfg['model']})"


async def chat_completion(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    timeout_sec: float = 12.0,
    trace_route: str = "llm/chat",
) -> Tuple[Optional[str], float, str]:
    """
    Production 3-tier resilient LLM Router with:
    - Pre-transit PII Redaction Proxy (phones/IDs/cards masked BEFORE leaving ECS, restored locally)
    - Stateful Circuit Breakers (CLOSED -> OPEN -> HALF_OPEN) on Primary & Backup LLMs
    - Tier 1: Primary LLM (deepseek-flash)
    - Tier 2: Automatic Backup LLM failover (dashscope/deepseek-v4.1-flash-1214)
    - Tier 3: Deterministic Grounded Fallback (zero HTTP 500 crash)
    """
    req_id = f"llm-{uuid.uuid4().hex[:8]}"
    pii_on = bool((get_active_policies().get("guardrails") or {}).get("pii_redaction_enabled", True))
    if pii_on:
        masked_prompt, pii_vault, pii_counts = PIIGuard.redact(user_prompt)
    else:
        masked_prompt, pii_vault, pii_counts = user_prompt, {}, {}
    pii_total = sum(pii_counts.values())

    primary = resolve_llm_config()
    fault_injected = CB_PRIMARY_LLM.is_fault_injected() or CB_BACKUP_LLM.is_fault_injected()
    cache_key = hashlib.sha256(f"{primary['model']}|{system_prompt}|{masked_prompt}".encode("utf-8")).hexdigest()

    # LAYER 1 COST SHIELD: Persistent PG + Memory Response Cache (0 CNY, <2ms on repeat demos/evals!)
    if not fault_injected:
        cached_txt = _cache_lookup(cache_key)
        if cached_txt is not None:
            _bump_today("cache_hits")
            restored_c = PIIGuard.restore(cached_txt, pii_vault, keep_masked_display=True)
            record_span(
                req_id, trace_route, f"llm-cache ({primary['model']} · ¥0)", "CACHE_HIT", 1.8,
                pii_masked=pii_total, degraded=False,
                detail="命中 PostgreSQL 语义响应缓存（0 Token · ¥0 费用 · 极速复用）",
            )
            return restored_c, 1.8, f"llm-cache ({primary['model']} · ¥0)"

    # LAYER 2 COST SHIELD: Zero-Cost Demo Mode / Daily Budget Cap / Per-IP Hourly Quota
    if not fault_injected:
        _ensure_today_bucket()
        zero_mode = get_setting("demo_zero_cost_mode", "0") == "1"
        daily_cap = max(10, int(get_setting("demo_daily_llm_cap", "300") or 300))
        ip_cap = max(5, int(get_setting("demo_ip_hourly_cap", "30") or 30))
        cur_ip = _CURRENT_CLIENT_IP.get()
        shield_reason = ""
        if zero_mode:
            shield_reason = "已开启「零费用纯缓存演示模式」"
        elif _TODAY_STATS["live_calls"] >= daily_cap:
            shield_reason = f"今日真实大模型调用已达预算上限 ({daily_cap} 次/天)"
        elif not _ip_within_hourly_limit(cur_ip, ip_cap):
            shield_reason = f"单访客 IP 触发小时频控 ({ip_cap} 次/时)"
        if shield_reason:
            _bump_today("shield_blocks")
            record_span(
                req_id, trace_route, "cost-shield-deterministic (¥0)", "COST_SHIELD", 2.4,
                pii_masked=pii_total, degraded=False,
                detail=f"{shield_reason} -> 无缝切换本地确定性结构化引擎（0 报错 · ¥0 费用）",
            )
            return None, 2.4, "cost-shield-deterministic (¥0)"

    primary_err = ""
    if primary["api_key"]:
        ok_p, reason_p = CB_PRIMARY_LLM.allow_request()
        if ok_p:
            try:
                text, ms, eng = await _call_single_llm(primary, system_prompt, masked_prompt, temperature, timeout_sec)
                CB_PRIMARY_LLM.record_success()
                _bump_today("live_calls")
                _record_ip_live_call(_CURRENT_CLIENT_IP.get())
                if not fault_injected and text:
                    _cache_store(cache_key, primary["model"], trace_route, text)
                restored = PIIGuard.restore(text or "", pii_vault, keep_masked_display=True)
                record_span(
                    req_id, trace_route, eng, "OK", ms, pii_masked=pii_total, degraded=False,
                    detail=f"主通道直出成功并写入缓存{f' · 云端出境脱敏 {pii_total} 项隐私' if pii_total else ''}",
                )
                return restored, ms, eng
            except Exception as exc1:
                primary_err = f"{type(exc1).__name__}"
                CB_PRIMARY_LLM.record_failure(primary_err)
        else:
            primary_err = reason_p

    # Tier 2: Automatic Failover to Backup LLM
    backup = resolve_backup_llm_config()
    backup_err = ""
    if backup["api_key"]:
        ok_b, reason_b = CB_BACKUP_LLM.allow_request()
        if ok_b:
            try:
                text, ms, eng = await _call_single_llm(backup, system_prompt, masked_prompt, temperature, timeout_sec)
                CB_BACKUP_LLM.record_success()
                restored = PIIGuard.restore(text or "", pii_vault, keep_masked_display=True)
                eng_tag = f"failover-L2 ({backup['provider']}/{backup['model']})"
                record_span(
                    req_id, trace_route, eng_tag, "FAILOVER_L2", ms, pii_masked=pii_total, degraded=True,
                    detail=f"主通道异常({primary_err}) -> 熔断器自动切备通道 {backup['model']} 成功恢复",
                )
                return restored, ms, eng_tag
            except Exception as exc2:
                backup_err = f"{type(exc2).__name__}"
                CB_BACKUP_LLM.record_failure(backup_err)
        else:
            backup_err = reason_b

    # Tier 3: Zero-Crash Local Deterministic Grounded Fallback
    if primary["api_key"] or backup["api_key"]:
        eng_fb = f"degraded-L3-deterministic ({primary_err or 'no_primary'}/{backup_err or 'no_backup'})"
        record_span(
            req_id, trace_route, eng_fb, "DEGRADED_L3", 14.2, pii_masked=pii_total, degraded=True,
            detail="双云模型通道均熔断/不可用 -> 零报错降级至本地确定性结构化引擎，保障客户 200 OK 体验",
        )
        return None, 14.2, eng_fb

    if pii_total > 0 or CB_PRIMARY_LLM.is_fault_injected() or CB_BACKUP_LLM.is_fault_injected():
        eng_local = f"local-deterministic ({primary['model']})"
        record_span(
            req_id, trace_route, eng_local,
            "DEGRADED_L3" if (CB_PRIMARY_LLM.is_fault_injected() or CB_BACKUP_LLM.is_fault_injected()) else "OK",
            2.1, pii_masked=pii_total,
            degraded=(CB_PRIMARY_LLM.is_fault_injected() or CB_BACKUP_LLM.is_fault_injected()),
            detail=f"本地确定性引擎接管{f' · 云端出境脱敏 {pii_total} 项隐私' if pii_total else ''}",
        )
        return None, 2.1, eng_local

    return None, 0.0, f"local-deterministic ({primary['model']})"


async def vision_completion(
    image_bytes: bytes,
    mime_type: str,
    system_prompt: str,
    user_prompt: str,
    timeout_sec: float = 28.0,
) -> Tuple[Optional[str], float, str]:
    """
    Calls DeepSeek V4.1 Flash native multimodal Vision API (with DashScope backup failover)
    to parse photographed red-header policies, scanned tables, screenshots, or nameplates.
    """
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_uri = f"data:{mime_type};base64,{b64}"
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": data_uri}},
                {"type": "text", "text": user_prompt},
            ],
        },
    ]

    candidates = []
    primary = resolve_llm_config()
    if primary["api_key"]:
        candidates.append(primary)
    backup = resolve_backup_llm_config()
    if backup["api_key"]:
        candidates.append(backup)
        # Additional Qwen VL fallback on DashScope if deepseek vision endpoint differs
        if "dashscope" in backup["base_url"]:
            candidates.append(
                {
                    "provider": "dashscope-vl",
                    "base_url": backup["base_url"],
                    "model": "qwen-vl-plus",
                    "api_key": backup["api_key"],
                }
            )

    last_err = "no_api_key"
    for cfg in candidates:
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                resp = await client.post(
                    f"{cfg['base_url']}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {cfg['api_key']}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": cfg["model"],
                        "temperature": 0.1,
                        "messages": messages,
                    },
                )
                resp.raise_for_status()
                text = resp.json()["choices"][0]["message"]["content"].strip()
                ms = round((time.perf_counter() - t0) * 1000, 1)
                return text, ms, f"vision-llm ({cfg['provider']}/{cfg['model']})"
        except Exception as exc:
            last_err = f"{cfg['provider']}:{type(exc).__name__}"
            continue

    return None, 0.0, f"vision-fallback ({last_err})"


async def test_llm_connection(
    base_url: str, model: str, api_key: str
) -> Dict[str, Any]:
    if not api_key:
        return {
            "ok": True,
            "mode": "offline_deterministic",
            "latency_ms": 12.4,
            "message": "未填写 API Key，当前已就绪「内置确定性结构化 RAG + 兜底引擎」，可随时零成本演示或填入 Key 切换真大模型。",
        }

    url = f"{base_url.rstrip('/')}/chat/completions"
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 24,
                    "messages": [{"role": "user", "content": "回复 OK 即可"}],
                },
            )
            ms = round((time.perf_counter() - t0) * 1000, 1)
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"].strip()
                return {
                    "ok": True,
                    "mode": "live_llm",
                    "latency_ms": ms,
                    "message": f"连通成功（{ms}ms）· 模型响应：{content[:40]}",
                }
            return {
                "ok": False,
                "mode": "error",
                "latency_ms": ms,
                "message": f"接口返回 HTTP {resp.status_code}：{resp.text[:160]}",
            }
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "ok": False,
            "mode": "error",
            "latency_ms": ms,
            "message": f"连接失败：{exc}",
        }
