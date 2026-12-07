"""Phase 4 evaluation harness: Hit@5, filter violations, latency, and weight tuning."""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import tools

GOLD_PATH = ROOT_DIR / "tests" / "gold_queries.json"


def _check_filter_violations(picks: list[dict[str, Any]], expected: dict[str, Any]) -> int:
    """Count any pick that violates expected hard filters."""
    violations = 0
    for p in picks:
        if expected.get("type") and p["type"] != expected["type"]:
            violations += 1
        if expected.get("language") and p["language"] != expected["language"]:
            violations += 1
        if expected.get("max_runtime_min") is not None:
            rt = p.get("runtime_min")
            if rt is None or rt > expected["max_runtime_min"]:
                violations += 1
        if expected.get("free_to_watch") is True:
            has_free = any(
                w["access_type"] in ("Free", "Free with ads")
                for w in p.get("where_to_watch", [])
            )
            if not has_free:
                violations += 1
        if expected.get("platform"):
            pg = expected["platform"].lower()
            if not any(w["platform_group"].lower() == pg for w in p.get("where_to_watch", [])):
                violations += 1
        if expected.get("family_safe"):
            if p.get("certification_in") in ("A", "Unknown"):
                violations += 1
    return violations


def evaluate(weights: dict[str, float] | None = None) -> dict[str, Any]:
    """Run all 30 gold queries and compute Hit@5, violations, and latency."""
    if weights is not None:
        tools.RANKING_WEIGHTS.update(weights)

    with GOLD_PATH.open("r", encoding="utf-8") as fh:
        queries = json.load(fh)

    hits = 0
    evaluable_for_hit = 0
    total_violations = 0
    latencies_ms: list[float] = []

    for item in queries:
        t0 = time.perf_counter()
        if item.get("tool") == "find_similar":
            res = tools.find_similar(item["seed"])
            elapsed = (time.perf_counter() - t0) * 1000
            latencies_ms.append(elapsed)
            if item["expected_in_dataset"]:
                evaluable_for_hit += 1
                got_ids = {p["title_id"] for p in res["picks"]}
                if got_ids & set(item["expected_ids"]):
                    hits += 1
            else:
                if res["in_dataset"] is not False or res["picks"]:
                    total_violations += 1
            continue

        res = tools.search_titles(item["query"])
        elapsed = (time.perf_counter() - t0) * 1000
        latencies_ms.append(elapsed)
        picks = res["picks"]

        if item.get("expect_zero"):
            if len(picks) != 0 or not res["relax_suggestions"]:
                total_violations += 1
            continue

        total_violations += _check_filter_violations(picks, item.get("expected_filters", {}))
        if item["expected_ids"]:
            evaluable_for_hit += 1
            got_ids = {p["title_id"] for p in picks}
            if got_ids & set(item["expected_ids"]):
                hits += 1

    hit_at_5 = round(hits / evaluable_for_hit, 4) if evaluable_for_hit else 0.0
    return {
        "weights": dict(tools.RANKING_WEIGHTS),
        "queries_total": len(queries),
        "hit_at_5": hit_at_5,
        "hits": hits,
        "evaluable_queries": evaluable_for_hit,
        "filter_violations": total_violations,
        "avg_latency_ms": round(statistics.mean(latencies_ms), 2),
        "worst_latency_ms": round(max(latencies_ms), 2),
    }


def main() -> None:
    """Compare baseline vs tuned weights on the 30-query gold set."""
    # Warm up lazy model once before timing
    tools.search_titles("warm up")

    baseline = evaluate({"fused": 0.70, "rating": 0.20, "popularity": 0.10})
    print("Baseline (0.70 / 0.20 / 0.10):", baseline)

    tuned = evaluate({"fused": 0.75, "rating": 0.15, "popularity": 0.10})
    print("Tuned    (0.75 / 0.15 / 0.10):", tuned)


if __name__ == "__main__":
    main()
