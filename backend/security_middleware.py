import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request

from .database import get_conn, now_iso, rows_to_list

JWT_SECRET = os.getenv("APP_SECRET_KEY", "aether-desk-dev-secret-change-me")
ROLE_RANK = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}

# Endpoints that enforce strict L3/L4 RBAC when caller passes an explicit role header or JWT
ADMIN_WRITE_PREFIXES = (
    "/api/studio/policies",
    "/api/governance/mode",
    "/api/governance/tenants",
    "/api/ivr/rules",
    "/api/webhooks/endpoints",
)

TENANT_COMPANY_MAP = {
    "华泰": "tenant-huatai",
    "金融": "tenant-huatai",
    "aether global": "tenant-global",
    "eu": "tenant-global",
    "global": "tenant-global",
}


def infer_tenant_id(company: str = "", lang: str = "zh") -> str:
    low = (company or "").lower()
    if lang and lang != "zh":
        return "tenant-global"
    for kw, tid in TENANT_COMPANY_MAP.items():
        if kw in low:
            return tid
    return "tenant-hongda"


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_dec(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


DEMO_ROLE_PROFILES: Dict[str, Dict[str, str]] = {
    "L4": {
        "id": "agent-wang",
        "username": "demo_l4_wang",
        "display_name": "王工 · 客服产研总监",
        "title": "L4 全权限管理（演示沙盒保护）",
        "avatar_text": "王",
        "avatar_color": "#1d4ed8",
        "role": "L4",
        "tenant_id": "all",
    },
    "L2": {
        "id": "agent-chen",
        "username": "demo_l2_chen",
        "display_name": "陈晓 · 业务坐席专员",
        "title": "L2 一线坐席（改策略/路由真实触发 403）",
        "avatar_text": "陈",
        "avatar_color": "#059669",
        "role": "L2",
        "tenant_id": "tenant-hongda",
    },
    "L1": {
        "id": "agent-zhao",
        "username": "demo_l1_zhao",
        "display_name": "小赵 · 新入职实习生",
        "title": "L1 受限分区（仅公开资料 · 越权全拦截）",
        "avatar_text": "赵",
        "avatar_color": "#d97706",
        "role": "L1",
        "tenant_id": "tenant-hongda",
    },
}


def issue_jwt_token(
    sub: str,
    role: str = "L4",
    tenant_id: str = "all",
    ttl_sec: int = 86400,
    is_demo: bool = True,
    display_name: str = "",
) -> str:
    header = _b64u(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64u(
        json.dumps(
            {
                "sub": sub,
                "role": role,
                "tenant_id": tenant_id,
                "is_demo": bool(is_demo),
                "display_name": display_name or sub,
                "iat": int(time.time()),
                "exp": int(time.time()) + ttl_sec,
            },
            separators=(",", ":"),
        ).encode()
    )
    sig = _b64u(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def verify_jwt_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            return None
        header, payload, sig = parts
        expected = _b64u(hmac.new(JWT_SECRET.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_b64u_dec(payload).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


def resolve_request_security_context(request: Request) -> Dict[str, Any]:
    """
    Resolves verified JWT Bearer token, HttpOnly fde_session JWT cookie, or explicit X-Demo-Role / X-Tenant-ID headers.
    Priority: Authorization Bearer > X-Demo-Role > fde_session Cookie > default demo L4 for direct API tooling.
    """
    auth = request.headers.get("Authorization", "")
    explicit_role = request.headers.get("X-Demo-Role", "").strip().upper()
    explicit_tenant = request.headers.get("X-Tenant-ID", "").strip()
    cookie_tok = (request.cookies.get("fde_session") or "").strip()

    if auth.lower().startswith("bearer "):
        claims = verify_jwt_token(auth[7:].strip())
        if not claims:
            return {"valid": False, "error": "Invalid or expired JWT signature", "sub": "anonymous", "role": "L1", "tenant_id": "tenant-hongda", "is_demo": True, "auth_type": "jwt_invalid"}
        return {
            "valid": True,
            "sub": claims.get("sub", "jwt-user"),
            "display_name": claims.get("display_name", claims.get("sub", "jwt-user")),
            "role": claims.get("role", "L2"),
            "tenant_id": explicit_tenant or claims.get("tenant_id", "all"),
            "is_demo": bool(claims.get("is_demo", True)),
            "auth_type": "jwt_hs256",
        }

    if explicit_role in ROLE_RANK:
        return {
            "valid": True,
            "sub": f"session-{explicit_role.lower()}",
            "display_name": f"演示角色 {explicit_role}",
            "role": explicit_role,
            "tenant_id": explicit_tenant or "all",
            "is_demo": True,
            "auth_type": "header_rbac",
        }

    if cookie_tok:
        claims = verify_jwt_token(cookie_tok)
        if claims:
            return {
                "valid": True,
                "sub": claims.get("sub", "agent-wang"),
                "display_name": claims.get("display_name", "王工 · 客服产研总监"),
                "role": claims.get("role", "L4"),
                "tenant_id": explicit_tenant or claims.get("tenant_id", "all"),
                "is_demo": bool(claims.get("is_demo", True)),
                "auth_type": "cookie_jwt",
            }

    return {
        "valid": True,
        "sub": "demo-api",
        "display_name": "王工 · 客服产研总监",
        "role": "L4",
        "tenant_id": explicit_tenant or "all",
        "is_demo": True,
        "auth_type": "demo_l4_session",
    }


def append_chained_audit_log(
    actor: str,
    role_level: str,
    action: str,
    query_text: str,
    result: str,
    detail: str,
    tenant_id: str = "tenant-hongda",
) -> str:
    """Append a tamper-evident SHA-256 hash-chained audit record into PostgreSQL/SQLite."""
    ts = now_iso()
    with get_conn() as conn:
        last = conn.execute(
            "SELECT entry_hash FROM audit_logs WHERE COALESCE(entry_hash, '') <> '' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = last["entry_hash"] if last else ("0" * 64)
        canonical = f"{prev_hash}|{tenant_id}|{actor}|{role_level}|{action}|{result}|{query_text[:120]}|{ts}"
        entry_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, tenant_id, prev_hash, entry_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (actor, role_level, action, query_text[:240], result, detail[:400], tenant_id, prev_hash, entry_hash, ts),
        )
    return entry_hash


def verify_audit_hash_chain(limit: int = 30) -> Dict[str, Any]:
    with get_conn() as conn:
        rows = rows_to_list(
            conn.execute(
                "SELECT id, actor, role_level, action, query_text, result, tenant_id, prev_hash, entry_hash, created_at "
                "FROM audit_logs WHERE COALESCE(entry_hash, '') <> '' ORDER BY id ASC"
            ).fetchall()
        )
    if not rows:
        # Bootstrap 1 genesis chained record so chain verification is always meaningful
        h = append_chained_audit_log(
            "安全合规守护进程", "L4", "AUDIT_CHAIN_GENESIS", "SHA256-CHAIN-INIT",
            "200_VERIFIED", "初始化全量操作日志 SHA-256 防篡改哈希链（符合金融等保三级留痕规范）", "all"
        )
        return {"ok": True, "verified_count": 1, "broken_links": 0, "latest_hash": h[:16] + "...", "intact": True}

    broken = 0
    prev = "0" * 64
    for r in rows:
        if r["prev_hash"] != prev:
            broken += 1
        canonical = f"{r['prev_hash']}|{r['tenant_id']}|{r['actor']}|{r['role_level']}|{r['action']}|{r['result']}|{r['query_text'][:120]}|{r['created_at']}"
        expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if r["entry_hash"] != expected:
            broken += 1
        prev = r["entry_hash"]

    return {
        "ok": True,
        "verified_count": len(rows),
        "broken_links": broken,
        "intact": broken == 0,
        "latest_hash": rows[-1]["entry_hash"][:20] + "...",
        "recent": [
            {
                "id": r["id"],
                "actor": r["actor"],
                "role": r["role_level"],
                "action": r["action"],
                "result": r["result"],
                "tenant_id": r["tenant_id"],
                "hash_short": r["entry_hash"][:14],
                "created_at": r["created_at"],
            }
            for r in rows[-min(limit, 8):][::-1]
        ],
    }


def backfill_tenant_ids() -> None:
    """Assign existing conversations/tickets/qa/ivr rows to their matching tenant_id for real RLS filtering."""
    with get_conn() as conn:
        convs = rows_to_list(conn.execute("SELECT id, customer_company, lang, tenant_id FROM conversations").fetchall())
        for c in convs:
            tid = infer_tenant_id(c.get("customer_company") or "", c.get("lang") or "zh")
            if c.get("tenant_id") != tid:
                conn.execute("UPDATE conversations SET tenant_id = ? WHERE id = ?", (tid, c["id"]))
        qas = rows_to_list(conn.execute("SELECT id, customer_company, tenant_id FROM qa_inspections").fetchall())
        for q in qas:
            tid = infer_tenant_id(q.get("customer_company") or "")
            if q.get("tenant_id") != tid:
                conn.execute("UPDATE qa_inspections SET tenant_id = ? WHERE id = ?", (tid, q["id"]))
        tks = rows_to_list(conn.execute("SELECT id, company, tenant_id FROM tickets").fetchall())
        for t in tks:
            tid = infer_tenant_id(t.get("company") or "")
            if t.get("tenant_id") != tid:
                conn.execute("UPDATE tickets SET tenant_id = ? WHERE id = ?", (tid, t["id"]))
        ivrs = rows_to_list(conn.execute("SELECT id, caller_company, lang, tenant_id FROM ivr_call_logs").fetchall())
        for iv in ivrs:
            tid = infer_tenant_id(iv.get("caller_company") or "", iv.get("lang") or "zh")
            if iv.get("tenant_id") != tid:
                conn.execute("UPDATE ivr_call_logs SET tenant_id = ? WHERE id = ?", (tid, iv["id"]))


def enforce_rbac_guard(request: Request, min_role: str = "L4") -> Dict[str, Any]:
    ctx = resolve_request_security_context(request)
    if not ctx["valid"]:
        append_chained_audit_log("未知令牌", "L1", "JWT_VERIFY_FAIL", request.url.path, "401_UNAUTHORIZED", ctx.get("error", ""), ctx["tenant_id"])
        raise HTTPException(status_code=401, detail="JWT 签名无效或已过期")
    if ROLE_RANK.get(ctx["role"], 1) < ROLE_RANK.get(min_role, 4):
        append_chained_audit_log(
            ctx["sub"], ctx["role"], "RBAC_ADMIN_DENIED", request.url.path, "403_FORBIDDEN",
            f"角色 {ctx['role']} 越权访问 {request.method} {request.url.path}（要求 ≥ {min_role}），已被安全中间件物理拦截",
            ctx["tenant_id"],
        )
        raise HTTPException(
            status_code=403,
            detail=f"403 Forbidden：当前角色 {ctx['role']} 无权执行管理写操作（需 ≥ {min_role}），事件已写入 SHA-256 防篡改审计链。",
        )
    return ctx
