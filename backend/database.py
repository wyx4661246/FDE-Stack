import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "fde_desk_pro_v3.db"
DB_PATH = Path(os.getenv("DATABASE_PATH", str(DEFAULT_DB)))
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(DB_PATH.parent / "uploads")))
PG_URL = os.getenv("AETHER_PG_URL", "").strip()

_pg_pool = None
_pg_pool_sem = threading.BoundedSemaphore(20)


def is_pg() -> bool:
    return bool(PG_URL)


def get_db_path() -> Path:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return DB_PATH


class _HybridRow(dict):
    """Supports both row['col'] dict access and row[0] positional index like sqlite3.Row."""

    def __init__(self, keys, values):
        super().__init__(zip(keys, values))
        self._vals = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)


class _PGCursorWrap:
    def __init__(self, cur):
        self._cur = cur

    def fetchone(self):
        r = self._cur.fetchone()
        if r is None:
            return None
        cols = [d[0] for d in self._cur.description]
        return _HybridRow(cols, r)

    def fetchall(self):
        rows = self._cur.fetchall()
        if not rows or not self._cur.description:
            return []
        cols = [d[0] for d in self._cur.description]
        return [_HybridRow(cols, r) for r in rows]

    @property
    def rowcount(self):
        return self._cur.rowcount


class _PGCompatConn:
    """Thin compatibility layer so SQLite-style `?` queries run natively on PostgreSQL."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    @staticmethod
    def _convert_sql(sql: str) -> str:
        # Convert SQLite `?` placeholders to PostgreSQL `%s` outside single-quoted literals
        out = []
        in_str = False
        i = 0
        n = len(sql)
        while i < n:
            ch = sql[i]
            if ch == "'":
                in_str = not in_str
                out.append(ch)
            elif ch == "?" and not in_str:
                out.append("%s")
            else:
                out.append(ch)
            i += 1
        return "".join(out)

    def execute(self, sql: str, params=()):
        cur = self._conn.cursor()
        pg_sql = self._convert_sql(sql)
        cur.execute(pg_sql, tuple(params) if params else None)
        return _PGCursorWrap(cur)

    def executemany(self, sql: str, seq_of_params):
        cur = self._conn.cursor()
        pg_sql = self._convert_sql(sql)
        rows = [tuple(p) for p in seq_of_params]
        if rows:
            from psycopg2.extras import execute_batch

            execute_batch(cur, pg_sql, rows, page_size=500)
        return _PGCursorWrap(cur)

    def executescript(self, script: str):
        pg_script = re.sub(
            r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
            "SERIAL PRIMARY KEY",
            script,
            flags=re.IGNORECASE,
        )
        cur = self._conn.cursor()
        for stmt in pg_script.split(";"):
            s = stmt.strip()
            if s:
                cur.execute(s)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()


def _get_pg_pool():
    global _pg_pool
    if _pg_pool is None:
        from psycopg2 import pool

        _pg_pool = pool.ThreadedConnectionPool(minconn=2, maxconn=20, dsn=PG_URL)
    return _pg_pool


@contextmanager
def get_conn():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if is_pg():
        p = _get_pg_pool()
        _pg_pool_sem.acquire()
        raw = None
        try:
            raw = p.getconn()
            wrapped = _PGCompatConn(raw)
            try:
                yield wrapped
                raw.commit()
            except Exception:
                raw.rollback()
                raise
        finally:
            if raw is not None:
                p.putconn(raw)
            _pg_pool_sem.release()
    else:
        conn = sqlite3.connect(str(get_db_path()), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agents (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                title TEXT NOT NULL,
                avatar_text TEXT NOT NULL,
                avatar_color TEXT NOT NULL,
                presence TEXT NOT NULL DEFAULT 'online',
                role TEXT NOT NULL DEFAULT 'L4'
            );

            CREATE TABLE IF NOT EXISTS kb_documents (
                id TEXT PRIMARY KEY,
                doc_code TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                doc_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                acl_level TEXT NOT NULL DEFAULT 'L2',
                effective_date TEXT NOT NULL,
                superseded_by TEXT DEFAULT '',
                page_count INTEGER DEFAULT 1,
                chunk_count INTEGER DEFAULT 0,
                summary TEXT DEFAULT '',
                raw_content TEXT NOT NULL,
                structured_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wiki_pages (
                id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                doc_code TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                acl_level TEXT NOT NULL DEFAULT 'L2',
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                compiled_md TEXT NOT NULL,
                conflict_note TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS canned_responses (
                id TEXT PRIMARY KEY,
                shortcut TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                content TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS customer_orders (
                order_no TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                company TEXT NOT NULL,
                product_model TEXT NOT NULL,
                product_name TEXT NOT NULL,
                qty INTEGER NOT NULL,
                total_amount TEXT NOT NULL,
                shipping_status TEXT NOT NULL,
                carrier TEXT NOT NULL,
                warranty_until TEXT NOT NULL,
                invoice_status TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                customer_company TEXT NOT NULL,
                customer_phone TEXT DEFAULT '138****6210',
                customer_role TEXT NOT NULL DEFAULT 'L2',
                customer_role_label TEXT NOT NULL DEFAULT '普通客户 / 采购 (L2)',
                channel TEXT NOT NULL DEFAULT 'web',
                status TEXT NOT NULL DEFAULT 'ai_active',
                assignee_id TEXT DEFAULT 'ai-fin',
                assignee_name TEXT DEFAULT '智宝 AI',
                priority TEXT NOT NULL DEFAULT 'normal',
                rag_mode TEXT NOT NULL DEFAULT 'fde',
                tags_json TEXT DEFAULT '[]',
                topic TEXT NOT NULL,
                unread_count INTEGER DEFAULT 0,
                sla_seconds_left INTEGER DEFAULT 180,
                csat_requested INTEGER DEFAULT 0,
                csat_score REAL DEFAULT 0,
                csat_comment TEXT DEFAULT '',
                customer_ltv TEXT DEFAULT '¥128,000',
                order_ref TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                sender_type TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                content TEXT NOT NULL,
                is_internal_note INTEGER DEFAULT 0,
                attachment_json TEXT DEFAULT '',
                rich_card_json TEXT DEFAULT '',
                citations_json TEXT DEFAULT '[]',
                trace_json TEXT DEFAULT '{}',
                rag_mode TEXT DEFAULT 'fde',
                latency_ms REAL DEFAULT 0,
                confidence REAL DEFAULT 0,
                blocked_acl INTEGER DEFAULT 0,
                is_read INTEGER DEFAULT 1,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tickets (
                id TEXT PRIMARY KEY,
                conversation_id TEXT DEFAULT '',
                title TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                company TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'high',
                status TEXT NOT NULL DEFAULT 'open',
                assignee TEXT NOT NULL DEFAULT '林工（技术支持）',
                sla_target TEXT NOT NULL DEFAULT '2 小时内响应',
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT NOT NULL,
                role_level TEXT NOT NULL,
                action TEXT NOT NULL,
                query_text TEXT NOT NULL,
                result TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS telemetry_spans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                req_id TEXT NOT NULL,
                route TEXT NOT NULL,
                engine TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms REAL DEFAULT 0,
                pii_masked INTEGER DEFAULT 0,
                degraded INTEGER DEFAULT 0,
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS idempotency_cache (
                idem_key TEXT PRIMARY KEY,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kb_chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                doc_code TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                section_path TEXT NOT NULL,
                page_no INTEGER DEFAULT 1,
                chunk_type TEXT NOT NULL DEFAULT 'manual_spec',
                acl_level TEXT NOT NULL DEFAULT 'L1',
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                content_hash TEXT NOT NULL,
                content TEXT NOT NULL,
                search_tokens TEXT DEFAULT '',
                qdrant_synced INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pending_actions (
                action_token TEXT PRIMARY KEY,
                conversation_id TEXT DEFAULT '',
                action_type TEXT NOT NULL,
                order_no TEXT NOT NULL,
                company TEXT NOT NULL,
                summary TEXT NOT NULL,
                amount_display TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                ticket_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                executed_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS agent_traces (
                trace_id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                role_level TEXT NOT NULL DEFAULT 'L2',
                route_mode TEXT NOT NULL DEFAULT 'multi_agent_dag',
                total_ms REAL DEFAULT 0,
                parallel_saved_ms REAL DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                cache_hit_ratio REAL DEFAULT 0,
                cost_cny REAL DEFAULT 0,
                critic_score REAL DEFAULT 1.0,
                critic_verdict TEXT DEFAULT 'APPROVED',
                spans_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS studio_policies (
                policy_key TEXT PRIMARY KEY,
                policy_json TEXT NOT NULL,
                updated_by TEXT DEFAULT 'system',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversation_memory (
                conv_id TEXT PRIMARY KEY,
                memory_json TEXT NOT NULL,
                turn_count INTEGER DEFAULT 0,
                active_thread_id TEXT DEFAULT '',
                raw_tokens INTEGER DEFAULT 0,
                compressed_tokens INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kg_entities (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                acl_level TEXT NOT NULL DEFAULT 'L1',
                doc_code TEXT DEFAULT '',
                props_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kg_edges (
                id TEXT PRIMARY KEY,
                src_id TEXT NOT NULL,
                rel_type TEXT NOT NULL,
                dst_id TEXT NOT NULL,
                weight REAL DEFAULT 1.0,
                doc_code TEXT DEFAULT '',
                evidence TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kb_sync_jobs (
                id TEXT PRIMARY KEY,
                source_name TEXT NOT NULL,
                sync_mode TEXT NOT NULL DEFAULT 'incremental_hash',
                total_scanned INTEGER DEFAULT 0,
                inserted INTEGER DEFAULT 0,
                updated INTEGER DEFAULT 0,
                skipped_unchanged INTEGER DEFAULT 0,
                deprecated INTEGER DEFAULT 0,
                duration_ms REAL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'SUCCESS',
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS qa_inspections (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                customer_company TEXT NOT NULL,
                assignee_name TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT 'web',
                total_score REAL NOT NULL DEFAULT 95.0,
                grade TEXT NOT NULL DEFAULT 'A',
                fcr_resolved INTEGER NOT NULL DEFAULT 1,
                redline_triggered INTEGER NOT NULL DEFAULT 0,
                redline_category TEXT DEFAULT '',
                dimensions_json TEXT NOT NULL DEFAULT '{}',
                violations_json TEXT NOT NULL DEFAULT '[]',
                ai_summary TEXT NOT NULL DEFAULT '',
                review_status TEXT NOT NULL DEFAULT 'auto_audited',
                reviewer_name TEXT DEFAULT '',
                review_comment TEXT DEFAULT '',
                inspected_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS routing_rules (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 50,
                channel TEXT NOT NULL DEFAULT 'all',
                condition_expr TEXT NOT NULL,
                target_group TEXT NOT NULL,
                target_agent TEXT NOT NULL,
                sla_seconds INTEGER NOT NULL DEFAULT 120,
                overflow_action TEXT NOT NULL DEFAULT '转回呼工单并发送安抚短信',
                enabled INTEGER NOT NULL DEFAULT 1,
                hit_count INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ivr_call_logs (
                id TEXT PRIMARY KEY,
                caller_name TEXT NOT NULL,
                caller_company TEXT NOT NULL,
                caller_tier TEXT NOT NULL DEFAULT 'standard',
                lang TEXT NOT NULL DEFAULT 'zh',
                current_node TEXT NOT NULL DEFAULT 'welcome',
                status TEXT NOT NULL DEFAULT 'active',
                matched_rule TEXT DEFAULT '',
                target_group TEXT DEFAULT '',
                target_agent TEXT DEFAULT '',
                wait_seconds INTEGER DEFAULT 0,
                overflowed INTEGER DEFAULT 0,
                sms_sent INTEGER DEFAULT 0,
                conversation_id TEXT DEFAULT '',
                trace_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tenants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                industry TEXT NOT NULL,
                plan_tier TEXT NOT NULL DEFAULT 'enterprise',
                deploy_mode TEXT NOT NULL DEFAULT 'saas_multitenant',
                qps_quota INTEGER NOT NULL DEFAULT 120,
                monthly_token_quota INTEGER NOT NULL DEFAULT 5000000,
                compliance_pack TEXT NOT NULL DEFAULT 'industrial_standard',
                default_lang TEXT NOT NULL DEFAULT 'zh',
                llm_endpoint TEXT NOT NULL DEFAULT 'deepseek-flash (云端加密)',
                data_residency TEXT NOT NULL DEFAULT '华东-杭州金融云隔离区',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS webhook_endpoints (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                name TEXT NOT NULL,
                direction TEXT NOT NULL DEFAULT 'outbound',
                channel TEXT NOT NULL DEFAULT 'wecom',
                target_url TEXT NOT NULL,
                secret_key TEXT NOT NULL,
                events_json TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1,
                success_count INTEGER NOT NULL DEFAULT 0,
                fail_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS webhook_events (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                endpoint_id TEXT DEFAULT '',
                direction TEXT NOT NULL DEFAULT 'outbound',
                channel TEXT NOT NULL DEFAULT 'wecom',
                event_type TEXT NOT NULL,
                signature TEXT DEFAULT '',
                signature_valid INTEGER NOT NULL DEFAULT 1,
                payload_json TEXT NOT NULL DEFAULT '{}',
                response_status INTEGER DEFAULT 200,
                attempts INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'delivered',
                error_msg TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bad_cases (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                source TEXT NOT NULL DEFAULT 'qa_redline',
                conversation_id TEXT DEFAULT '',
                query_text TEXT NOT NULL,
                bad_answer TEXT NOT NULL,
                expected_answer TEXT DEFAULT '',
                root_cause TEXT NOT NULL DEFAULT '合规/知识偏差',
                must_include_kw TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                promoted_eval_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS eval_cases (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role_level TEXT NOT NULL DEFAULT 'L2',
                query_text TEXT NOT NULL,
                must_include_json TEXT NOT NULL DEFAULT '[]',
                must_not_include_json TEXT NOT NULL DEFAULT '[]',
                expect_blocked INTEGER NOT NULL DEFAULT 0,
                source_bad_case_id TEXT DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ab_experiments (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                variant_a_label TEXT NOT NULL,
                variant_b_label TEXT NOT NULL,
                traffic_split_b INTEGER NOT NULL DEFAULT 50,
                status TEXT NOT NULL DEFAULT 'completed',
                winner TEXT DEFAULT '',
                metrics_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outbound_campaigns (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                name TEXT NOT NULL,
                scene TEXT NOT NULL,
                script_prompt TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ready',
                total_targets INTEGER NOT NULL DEFAULT 0,
                completed_count INTEGER NOT NULL DEFAULT 0,
                grade_a_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outbound_tasks (
                id TEXT PRIMARY KEY,
                campaign_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                customer_name TEXT NOT NULL,
                company TEXT NOT NULL,
                phone TEXT NOT NULL,
                context_note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                intent_grade TEXT DEFAULT '',
                summary TEXT DEFAULT '',
                transcript_json TEXT NOT NULL DEFAULT '[]',
                follow_up_ticket_id TEXT DEFAULT '',
                called_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS wfm_shifts (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'tenant-hongda',
                shift_name TEXT NOT NULL,
                time_range TEXT NOT NULL,
                predicted_calls INTEGER NOT NULL DEFAULT 0,
                agents_without_ai INTEGER NOT NULL DEFAULT 0,
                agents_with_ai INTEGER NOT NULL DEFAULT 0,
                assigned_agents TEXT NOT NULL DEFAULT '',
                sla_target_pct REAL NOT NULL DEFAULT 85.0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS llm_response_cache (
                cache_key TEXT PRIMARY KEY,
                model_name TEXT NOT NULL,
                route_tag TEXT DEFAULT '',
                response_text TEXT NOT NULL,
                hit_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_hit_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        # Safe additive schema migration & indexes for both PG and SQLite
        for idx_sql in [
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(doc_id)",
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_status_acl ON kb_chunks(status, acl_level)",
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_hash ON kb_chunks(content_hash)",
            "CREATE INDEX IF NOT EXISTS idx_kg_edges_src ON kg_edges(src_id)",
            "CREATE INDEX IF NOT EXISTS idx_kg_edges_dst ON kg_edges(dst_id)",
            "CREATE INDEX IF NOT EXISTS idx_kg_entities_type ON kg_entities(entity_type)",
        ]:
            try:
                conn.execute(idx_sql)
                conn.commit()
            except Exception:
                conn.rollback()
        # Safe additive schema migration for search_tokens & native DB inverted index (PG GIN / SQLite FTS5)
        try:
            if is_pg():
                conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS version INTEGER DEFAULT 1")
                conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS lang TEXT DEFAULT 'zh'")
                conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS tenant_id TEXT DEFAULT 'tenant-hongda'")
                conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS lang TEXT DEFAULT 'zh'")
                conn.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS translated_content TEXT DEFAULT ''")
                conn.execute("ALTER TABLE tickets ADD COLUMN IF NOT EXISTS tenant_id TEXT DEFAULT 'tenant-hongda'")
                conn.execute("ALTER TABLE qa_inspections ADD COLUMN IF NOT EXISTS tenant_id TEXT DEFAULT 'tenant-hongda'")
                conn.execute("ALTER TABLE ivr_call_logs ADD COLUMN IF NOT EXISTS tenant_id TEXT DEFAULT 'tenant-hongda'")
                conn.execute("ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS tenant_id TEXT DEFAULT 'tenant-hongda'")
                conn.execute("ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS prev_hash TEXT DEFAULT ''")
                conn.execute("ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS entry_hash TEXT DEFAULT ''")
                conn.execute("ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS search_tokens TEXT DEFAULT ''")
                # Defer PG GIN index creation until bulk seed completes (3s cold-start vs 3m row-by-row GIN flush)
                cnt = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks").fetchone()["c"]
                if cnt >= 1000:
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_kb_chunks_gin ON kb_chunks USING GIN (to_tsvector('simple', COALESCE(search_tokens, '')))"
                    )
                conn.commit()
            else:
                def _ensure_col(tbl: str, col: str, ddl: str):
                    existing = [r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                    if col not in existing:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")

                _ensure_col("conversations", "version", "INTEGER DEFAULT 1")
                _ensure_col("conversations", "lang", "TEXT DEFAULT 'zh'")
                _ensure_col("conversations", "tenant_id", "TEXT DEFAULT 'tenant-hongda'")
                _ensure_col("messages", "lang", "TEXT DEFAULT 'zh'")
                _ensure_col("messages", "translated_content", "TEXT DEFAULT ''")
                _ensure_col("tickets", "tenant_id", "TEXT DEFAULT 'tenant-hongda'")
                _ensure_col("qa_inspections", "tenant_id", "TEXT DEFAULT 'tenant-hongda'")
                _ensure_col("ivr_call_logs", "tenant_id", "TEXT DEFAULT 'tenant-hongda'")
                _ensure_col("audit_logs", "tenant_id", "TEXT DEFAULT 'tenant-hongda'")
                _ensure_col("audit_logs", "prev_hash", "TEXT DEFAULT ''")
                _ensure_col("audit_logs", "entry_hash", "TEXT DEFAULT ''")
                _ensure_col("kb_chunks", "search_tokens", "TEXT DEFAULT ''")
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(chunk_id UNINDEXED, search_tokens, tokenize='unicode61')"
                )
                conn.commit()
        except Exception:
            conn.rollback()


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_setting(key: str, default: str = "") -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, now_iso()),
        )


def get_all_settings() -> Dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


def row_to_dict(row: Optional[Any]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


def rows_to_list(rows: List[Any]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]
