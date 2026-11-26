"""A bounded Chat Completions selector. It can select only an eligible plan ID."""

import json
import os
import time

import httpx


def select_candidate(candidates):
    start = time.monotonic()
    model = os.getenv("FLOWSHIELD_LLM_MODEL")
    endpoint = os.getenv("FLOWSHIELD_LLM_URL")
    result = {
        "id": "WAIT",
        "model": model,
        "latency_ms": 0,
        "reason": "NO_ELIGIBLE_CANDIDATE",
    }
    if not candidates:
        return result
    if not model or not endpoint:
        return result | {"reason": "MODEL_UNCONFIGURED"}
    headers = {}
    if token := os.getenv("FLOWSHIELD_LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {token}"
    body = {
        "model": model,
        "max_tokens": 64,
        "messages": [
            {
                "role": "system",
                "content": "Select one eligible opportunity after considering expected net edge, "
                'inventory, liquidity and age. Return exactly {"id":"candidate ID"} or {"id":"WAIT"}. '
                "Prefer WAIT if the opportunity is uncertain.",
            },
            {"role": "user", "content": json.dumps(candidates, separators=(",", ":"))},
        ],
    }
    try:
        response = httpx.post(endpoint, json=body, headers=headers, timeout=4.0)
        response.raise_for_status()
        decision = json.loads(response.json()["choices"][0]["message"]["content"])
        valid_ids = {c["id"] for c in candidates} | {"WAIT"}
        if not isinstance(decision, dict) or set(decision) != {"id"} or decision["id"] not in valid_ids:
            raise ValueError("invalid selection")
        result.update(id=decision["id"], reason="MODEL_DECISION")
    except (TypeError, ValueError, KeyError, IndexError, httpx.HTTPError):
        result["reason"] = "MODEL_ERROR"
    result["latency_ms"] = round(1000 * (time.monotonic() - start))
    if result["latency_ms"] >= 4000:
        result.update(id="WAIT", reason="MODEL_TIMEOUT")
    return result


def local_selection(candidates, training):
    """Regularized intercept by direction, learned from completed baseline hedges.

    Prior weight 2, prior shortfall -5 bps, prior spread 10 bps. Require observed
    data for the direction and shrink forecasts by one estimated standard error.
    Outcomes are PAPER training labels and provide no guarantee of future edge.
    """
    from decimal import Decimal as D

    start = time.monotonic()
    forecasts = []
    for candidate in candidates:
        row = training.get(candidate["direction"])
        if not row or not row["n"]:
            continue
        weight = D(row["n"] + 2)
        mean = (D(row["total"]) - 10) / weight
        variance = max(D(0), (D(row["squares"]) + 250) / weight - mean * mean)
        adjusted = D(candidate["net_bps"]) + mean - (variance / weight).sqrt()
        forecasts.append((adjusted, candidate["id"], row["n"]))
    best = max(forecasts, default=None)
    ready = best is not None and best[0] >= 30
    return {
        "id": best[1] if ready else "WAIT",
        "model": "local-hedge-shortfall-v1",
        "reason": "LEARNED_SELECTION" if ready else ("LEARNED_EDGE_BELOW_LIMIT" if best else "MODEL_COLD_START"),
        "training_count": best[2] if best else 0,
        "adjusted_edge_bps": str(best[0]) if best else None,
        "latency_ms": round(1000 * (time.monotonic() - start)),
    }
