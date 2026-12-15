import asyncio
import math
import os
import resource
import sys
import time
import uuid
from typing import Any, Dict, List

from .graph_rag import extract_query_entities, get_inverted_index_engine_name, search_kb_chunks, traverse_multihop
from .resilience import RATE_LIMITER, record_span

LOAD_WORKLOADS = {
    "mixed": [
        ("INV-75K-PRO 接线力矩 散热净空 Modbus 0x2000", "L2"),
        ("ORD-2026-08914 报 E08 散热器过温 SP-FAN-24V-HD", "L2"),
        ("SRV-15K-A E19 编码器 SP-ENC-23BIT 上门调试费", "L2"),
        ("变频器断电等待 10 分钟 36V 高压放电安全红线", "L1"),
        ("声屏障 隔音板 高速公路", "L1"),
        ("PLC-X500-PRO EtherCAT E23 同步丢帧", "L2"),
    ],
    "inverted_index": [
        ("INV-75K-PRO 接线力矩 散热净空", "L2"),
        ("声屏障 铁路桥梁 隔音围挡", "L1"),
        ("塑料桶 化工桶 包装规格", "L1"),
        ("Modbus 0x2000 P02.11 加速时间", "L2"),
    ],
    "graph_rag": [
        ("ORD-2026-08914 INV-75K-PRO E08", "L2"),
        ("SRV-15K-A E19 SP-ENC-23BIT", "L2"),
        ("INV-160K-HV E11 直流母线过压", "L2"),
    ],
}


def get_process_memory_mb() -> float:
    """Returns current Python process RSS in MB across both macOS and Linux ECS."""
    try:
        if os.path.exists("/proc/self/status"):
            with open("/proc/self/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1])
                        return round(kb / 1024.0, 1)
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # macOS returns bytes, Linux returns kilobytes
        if sys.platform == "darwin":
            return round(rss / (1024.0 * 1024.0), 1)
        return round(rss / 1024.0, 1)
    except Exception:
        return 0.0


def _percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 2)
    return round(sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f), 2)


async def run_concurrency_load_test(
    concurrency: int = 20,
    total_requests: int = 60,
    mode: str = "mixed",
) -> Dict[str, Any]:
    """
    Fires REAL concurrent async requests through Token-Bucket Rate Limiter + Native DB Inverted Index
    + SQL Recursive GraphRAG to measure authentic QPS, P50/P90/P95/P99 latency, and memory footprint.
    """
    concurrency = max(1, min(int(concurrency), 60))
    total_requests = max(concurrency, min(int(total_requests), 150))
    corpus = LOAD_WORKLOADS.get(mode, LOAD_WORKLOADS["mixed"])

    sem = asyncio.Semaphore(concurrency)
    latencies: List[float] = []
    ok_cnt = 0
    rate_limited_cnt = 0
    err_cnt = 0

    t_all0 = time.perf_counter()

    async def _one_req(idx: int):
        nonlocal ok_cnt, rate_limited_cnt, err_cnt
        q, role = corpus[idx % len(corpus)]
        async with sem:
            req_t0 = time.perf_counter()
            if not RATE_LIMITER.acquire(1.0):
                rate_limited_cnt += 1
                latencies.append(round((time.perf_counter() - req_t0) * 1000, 2))
                return
            try:
                if mode == "graph_rag":
                    seeds = await asyncio.to_thread(extract_query_entities, q, role, "ORD-2026-08914")
                    await asyncio.to_thread(traverse_multihop, seeds, role, 2, 16)
                elif mode == "inverted_index":
                    await asyncio.to_thread(search_kb_chunks, q, role, 5, None, False)
                else:
                    if idx % 2 == 0:
                        await asyncio.to_thread(search_kb_chunks, q, role, 5, None, False)
                    else:
                        seeds = await asyncio.to_thread(extract_query_entities, q, role, "ORD-2026-08914")
                        await asyncio.to_thread(traverse_multihop, seeds, role, 2, 16)
                ok_cnt += 1
            except Exception:
                err_cnt += 1
            finally:
                latencies.append(round((time.perf_counter() - req_t0) * 1000, 2))

    await asyncio.gather(*(_one_req(i) for i in range(total_requests)))
    wall_sec = max(0.001, time.perf_counter() - t_all0)
    wall_ms = round(wall_sec * 1000, 1)
    qps = round(total_requests / wall_sec, 1)

    latencies.sort()
    p50 = _percentile(latencies, 0.50)
    p90 = _percentile(latencies, 0.90)
    p95 = _percentile(latencies, 0.95)
    p99 = _percentile(latencies, 0.99)
    avg_ms = round(sum(latencies) / max(len(latencies), 1), 2)
    rss_mb = get_process_memory_mb()

    # Latency histogram buckets for frontend bar visualization
    buckets = [
        {"label": "<10ms", "count": sum(1 for x in latencies if x < 10)},
        {"label": "10~25ms", "count": sum(1 for x in latencies if 10 <= x < 25)},
        {"label": "25~50ms", "count": sum(1 for x in latencies if 25 <= x < 50)},
        {"label": "50~100ms", "count": sum(1 for x in latencies if 50 <= x < 100)},
        {"label": ">100ms", "count": sum(1 for x in latencies if x >= 100)},
    ]

    record_span(
        f"load-{uuid.uuid4().hex[:8]}",
        "/api/sre/load-test",
        f"AsyncLoadTester({concurrency}c/{mode})",
        "OK" if err_cnt == 0 else "WARN",
        wall_ms,
        detail=f"{concurrency} 并发 × {total_requests} 请求压测完成：吞吐 {qps} QPS · P50={p50}ms · P95={p95}ms · P99={p99}ms · 429限流={rate_limited_cnt} · 进程内存={rss_mb}MB",
    )

    return {
        "ok": True,
        "mode": mode,
        "index_engine": get_inverted_index_engine_name(),
        "concurrency": concurrency,
        "total_requests": total_requests,
        "succeeded": ok_cnt,
        "rate_limited_429": rate_limited_cnt,
        "errors": err_cnt,
        "error_rate_pct": round(err_cnt / max(total_requests, 1) * 100, 2),
        "wall_ms": wall_ms,
        "qps": qps,
        "latency": {
            "min": round(latencies[0], 2) if latencies else 0.0,
            "avg": avg_ms,
            "p50": p50,
            "p90": p90,
            "p95": p95,
            "p99": p99,
            "max": round(latencies[-1], 2) if latencies else 0.0,
        },
        "buckets": buckets,
        "rss_mb": rss_mb,
        "rate_limiter": RATE_LIMITER.snapshot(),
    }
