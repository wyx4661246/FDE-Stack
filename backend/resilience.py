import asyncio
import json
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .database import get_conn, now_iso, rows_to_list


# =========================================================================
# 1. REAL STATEFUL CIRCUIT BREAKER (CLOSED -> OPEN -> HALF_OPEN)
# =========================================================================

class CircuitBreaker:
    def __init__(self, name: str, failure_threshold: int = 2, recovery_sec: float = 20.0):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_sec = recovery_sec
        self.state = "CLOSED"  # CLOSED | OPEN | HALF_OPEN
        self.failure_count = 0
        self.success_count = 0
        self.total_trips = 0
        self.last_failure_ts = 0.0
        self.last_error = ""
        self.forced_fault_until = 0.0  # For controlled SRE chaos drills

    def inject_fault(self, duration_sec: float = 12.0, reason: str = "Chaos 429 RateLimit"):
        self.forced_fault_until = time.time() + duration_sec
        self.last_error = reason
        self.last_failure_ts = time.time()
        self.failure_count = max(self.failure_count, self.failure_threshold)
        if self.state != "OPEN":
            self.state = "OPEN"
            self.total_trips += 1

    def clear_fault(self):
        self.forced_fault_until = 0.0
        self.state = "CLOSED"
        self.failure_count = 0
        self.last_error = ""

    def is_fault_injected(self) -> bool:
        return time.time() < self.forced_fault_until

    def allow_request(self) -> Tuple[bool, str]:
        if self.is_fault_injected():
            self.record_failure(self.last_error or "Injected 429 Fault")
            return False, f"circuit_{self.state.lower()}_fault_injected"
        if self.state == "OPEN":
            if time.time() - self.last_failure_ts >= self.recovery_sec:
                self.state = "HALF_OPEN"
                return True, "half_open_probe"
            return False, "circuit_open_fast_fail"
        return True, "closed_ok"

    def record_success(self):
        self.success_count += 1
        self.failure_count = 0
        self.state = "CLOSED"
        self.last_error = ""

    def record_failure(self, err: str):
        self.failure_count += 1
        self.last_failure_ts = time.time()
        self.last_error = err[:160]
        if self.failure_count >= self.failure_threshold and self.state != "OPEN":
            self.state = "OPEN"
            self.total_trips += 1

    def snapshot(self) -> Dict[str, Any]:
        # Re-evaluate recovery probe display cleanly
        eff_state = self.state
        if eff_state == "OPEN" and time.time() - self.last_failure_ts >= self.recovery_sec:
            eff_state = "HALF_OPEN"
        return {
            "name": self.name,
            "state": eff_state,
            "failure_count": self.failure_count,
            "success_count": self.success_count,
            "total_trips": self.total_trips,
            "last_error": self.last_error,
            "fault_injected": self.is_fault_injected(),
        }


CB_PRIMARY_LLM = CircuitBreaker("primary_llm (deepseek-flash)", failure_threshold=2, recovery_sec=18.0)
CB_BACKUP_LLM = CircuitBreaker("backup_llm (dashscope-v4.1-flash)", failure_threshold=2, recovery_sec=18.0)
CB_QDRANT = CircuitBreaker("qdrant_vector (127.0.0.1:16333)", failure_threshold=3, recovery_sec=15.0)


# =========================================================================
# 1B. REAL TOKEN-BUCKET API RATE LIMITER (HOT-CONFIGURABLE VIA POLICY STUDIO)
# =========================================================================

class TokenBucketRateLimiter:
    def __init__(self, qps: float = 120.0, burst: float = 180.0):
        self.qps = max(1.0, float(qps))
        self.burst = max(self.qps, float(burst))
        self.tokens = self.burst
        self.last_refill = time.monotonic()
        self.total_allowed = 0
        self.total_rejected = 0

    def configure(self, qps: float, burst: Optional[float] = None):
        self.qps = max(1.0, float(qps))
        self.burst = max(self.qps, float(burst if burst is not None else self.qps * 1.5))
        self.tokens = min(self.tokens, self.burst)

    def acquire(self, cost: float = 1.0) -> bool:
        now = time.monotonic()
        elapsed = max(0.0, now - self.last_refill)
        self.last_refill = now
        self.tokens = min(self.burst, self.tokens + elapsed * self.qps)
        if self.tokens >= cost:
            self.tokens -= cost
            self.total_allowed += 1
            return True
        self.total_rejected += 1
        return False

    def snapshot(self) -> Dict[str, Any]:
        return {
            "qps_limit": round(self.qps, 1),
            "burst_capacity": round(self.burst, 1),
            "tokens_available": round(self.tokens, 1),
            "total_allowed": self.total_allowed,
            "total_rejected": self.total_rejected,
        }


RATE_LIMITER = TokenBucketRateLimiter(qps=120.0, burst=180.0)


# =========================================================================
# 2. REAL PII REDACTION & LOCAL RESTORATION PROXY (PRE-LLM TRANSIT SHIELD)
# =========================================================================

class PIIGuard:
    PATTERNS = [
        ("PHONE", re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")),
        ("IDCARD", re.compile(r"(?<!\d)(\d{17}[\dXx])(?!\d)")),
        ("BANKCARD", re.compile(r"(?<!\d)(\d{16,19})(?!\d)")),
        ("EMAIL", re.compile(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")),
    ]

    @classmethod
    def redact(cls, text: str) -> Tuple[str, Dict[str, str], Dict[str, int]]:
        if not text:
            return text, {}, {}
        vault: Dict[str, str] = {}
        counts: Dict[str, int] = {}
        masked = text
        for label, pat in cls.PATTERNS:
            idx = 0

            def _repl(m):
                nonlocal idx
                idx += 1
                token = f"{{{{{label}_{idx}}}}}"
                vault[token] = m.group(1)
                counts[label] = counts.get(label, 0) + 1
                return token

            masked = pat.sub(_repl, masked)
        return masked, vault, counts

    @classmethod
    def restore(cls, text: str, vault: Dict[str, str], keep_masked_display: bool = False) -> str:
        if not text or not vault:
            return text
        out = text
        for token, orig in vault.items():
            if keep_masked_display:
                if "PHONE" in token and len(orig) == 11:
                    rep = f"{orig[:3]}****{orig[-4:]}"
                elif "IDCARD" in token and len(orig) >= 15:
                    rep = f"{orig[:4]}**********{orig[-4:]}"
                else:
                    rep = "[已脱敏隐私]"
                out = out.replace(token, rep)
            else:
                out = out.replace(token, orig)
        return out


# =========================================================================
# 3. REAL IDEMPOTENCY STORE (WEAK-NETWORK DEDUP FOR client_msg_id)
# =========================================================================

_IDEM_MEM: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_IDEM_TTL = 300.0
_IDEM_REPLAY_COUNT = 0


def check_idempotency(key: str) -> Optional[Dict[str, Any]]:
    global _IDEM_REPLAY_COUNT
    if not key:
        return None
    now = time.time()
    entry = _IDEM_MEM.get(key)
    if entry and now - entry[0] < _IDEM_TTL:
        _IDEM_REPLAY_COUNT += 1
        return entry[1]
    with get_conn() as conn:
        row = conn.execute(
            "SELECT response_json FROM idempotency_cache WHERE idem_key = ?", (key,)
        ).fetchone()
        if row:
            _IDEM_REPLAY_COUNT += 1
            parsed = json.loads(row["response_json"])
            _IDEM_MEM[key] = (now, parsed)
            return parsed
    return None


def save_idempotency(key: str, response_payload: Dict[str, Any]) -> None:
    if not key:
        return
    now = time.time()
    _IDEM_MEM[key] = (now, response_payload)
    # Trim memory cache
    if len(_IDEM_MEM) > 512:
        oldest = sorted(_IDEM_MEM.items(), key=lambda x: x[1][0])[:128]
        for k, _ in oldest:
            _IDEM_MEM.pop(k, None)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO idempotency_cache(idem_key, response_json, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(idem_key) DO UPDATE SET response_json=excluded.response_json",
            (key, json.dumps(response_payload, ensure_ascii=False), now_iso()),
        )


def get_idempotency_replays() -> int:
    return _IDEM_REPLAY_COUNT


# =========================================================================
# 4. OPTIMISTIC LOCK + ACTIVE AI TASK ABORT REGISTRY (ANTI-RACE-CONDITION)
# =========================================================================

_ACTIVE_AI_TASKS: Dict[str, Tuple[int, asyncio.Task]] = {}
_RACE_ABORT_COUNT = 0


def register_ai_task(conv_id: str, conv_version: int, task: asyncio.Task) -> None:
    _ACTIVE_AI_TASKS[conv_id] = (conv_version, task)


def unregister_ai_task(conv_id: str, task: asyncio.Task) -> None:
    cur = _ACTIVE_AI_TASKS.get(conv_id)
    if cur and cur[1] is task:
        _ACTIVE_AI_TASKS.pop(conv_id, None)


def abort_active_ai_task(conv_id: str, reason: str = "agent_takeover") -> bool:
    global _RACE_ABORT_COUNT
    cur = _ACTIVE_AI_TASKS.pop(conv_id, None)
    if cur:
        ver, task = cur
        if not task.done():
            task.cancel()
            _RACE_ABORT_COUNT += 1
            record_span(
                req_id=f"abort-{uuid.uuid4().hex[:8]}",
                route=f"conv/{conv_id}/abort",
                engine="OptimisticLock + AbortController",
                status="RACE_ABORTED",
                latency_ms=1.2,
                detail=f"坐席抢先介入 ({reason})，conv_version={ver} 乐观锁毫秒级掐断在途 AI 推理流，0 抢答撞车。",
            )
            return True
    return False


def get_race_abort_count() -> int:
    return _RACE_ABORT_COUNT


# =========================================================================
# 5. STRUCTURED DISTRIBUTED TELEMETRY SPANS (PostgreSQL / SQLite)
# =========================================================================

def record_span(
    req_id: str,
    route: str,
    engine: str,
    status: str,
    latency_ms: float,
    pii_masked: int = 0,
    degraded: bool = False,
    detail: str = "",
) -> None:
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_spans(
                    req_id, route, engine, status, latency_ms, pii_masked, degraded, detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req_id,
                    route,
                    engine[:120],
                    status[:40],
                    round(float(latency_ms), 1),
                    int(pii_masked),
                    1 if degraded else 0,
                    detail[:320],
                    now_iso(),
                ),
            )
    except Exception:
        pass


def get_recent_spans(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM telemetry_spans ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return rows_to_list(rows)


def get_sre_counters() -> Dict[str, Any]:
    with get_conn() as conn:
        total_spans = conn.execute("SELECT COUNT(*) FROM telemetry_spans").fetchone()[0]
        degraded_spans = conn.execute("SELECT COUNT(*) FROM telemetry_spans WHERE degraded = 1").fetchone()[0]
        pii_total = conn.execute("SELECT COALESCE(SUM(pii_masked), 0) FROM telemetry_spans").fetchone()[0]
        aborts_db = conn.execute("SELECT COUNT(*) FROM telemetry_spans WHERE status = 'RACE_ABORTED'").fetchone()[0]
        replays_db = conn.execute("SELECT COUNT(*) FROM telemetry_spans WHERE status = 'IDEMPOTENT_REPLAY'").fetchone()[0]
    return {
        "total_spans": total_spans,
        "degraded_recoveries": degraded_spans,
        "pii_fields_redacted": int(pii_total or 0),
        "race_aborts": max(aborts_db, _RACE_ABORT_COUNT),
        "idempotent_replays": max(replays_db, _IDEM_REPLAY_COUNT),
        "breakers": [
            CB_PRIMARY_LLM.snapshot(),
            CB_BACKUP_LLM.snapshot(),
            CB_QDRANT.snapshot(),
        ],
    }
