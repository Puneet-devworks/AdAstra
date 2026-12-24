"""Focused agentic retrieval tools and single-flight SHA-256 media observation cache."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from backend.engine.governor import (
    FATAL_ERROR_CATEGORIES,
    FatalApiError,
    UsageGovernor,
    classify_exception,
    compute_conservative_reservation,
    estimate_usage_cost,
)
from backend.engine.ledger import ApiAttemptLedger
from backend.providers.llm_client import LLMClient, UnsupportedModalityError


ENGINE_DIR = Path(__file__).resolve().parent
CACHE_DIR = Path(os.environ.get("ADAS_CACHE_DIR", str(ENGINE_DIR.parent / "cache")))
MEDIA_CACHE_PATH = CACHE_DIR / "media_obs.json"
INSPECTION_PROMPT_VERSION = "v2.3.1"
MEDIA_INSPECTION_PROMPT = (
    "Inspect this marketing creative asset objectively. "
    "For an image, describe: main subject/product, setting/background, on-screen text/offer, and CTA/visual hierarchy. "
    "For a video, describe: opening scene (00:00-00:03), key scene transitions with exact MM:SS timestamps, "
    "when the product/demo/app/offer appears, on-screen text, and CTA. Be concise and factual."
)
MEDIA_TEMPERATURE = 0.0
MEDIA_MAX_OUTPUT_TOKENS = 1024
MEDIA_THINKING_BUDGET = 256
_MEDIA_CONFIG_HASH = hashlib.sha256(
    f"{INSPECTION_PROMPT_VERSION}|{MEDIA_INSPECTION_PROMPT}|{MEDIA_TEMPERATURE}|{MEDIA_MAX_OUTPUT_TOKENS}|{MEDIA_THINKING_BUDGET}".encode("utf-8")
).hexdigest()[:12]

_CACHE_LOCK = threading.Lock()
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[tuple[str, str, str], dict[str, Any]] = {}


def _cache_key(sha256: str, model_name: str) -> str:
    return f"{sha256}:{model_name}:{_MEDIA_CONFIG_HASH}"


def _load_media_cache() -> dict[str, dict[str, Any]]:
    if not MEDIA_CACHE_PATH.is_file():
        return {}
    try:
        return json.loads(MEDIA_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_media_cache(cache: dict[str, dict[str, Any]]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MEDIA_CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, MEDIA_CACHE_PATH)


def extract_usage(response: Any, model_name: str, call_type: str) -> dict[str, Any]:
    """Extract full token accounting and response model_version without fabricating missing values."""
    usage = getattr(response, "usage_metadata", None)
    model_ver = getattr(response, "model_version", None)
    if usage is None:
        return {
            "model": model_name,
            "model_version": model_ver,
            "call_type": call_type,
            "prompt_tokens": None,
            "output_tokens": None,
            "thinking_tokens": None,
            "cached_tokens": None,
            "total_tokens": None,
        }
    prompt_t = getattr(usage, "prompt_token_count", None)
    output_t = getattr(usage, "candidates_token_count", None)
    thinking_t = getattr(usage, "thoughts_token_count", None)
    cached_t = getattr(usage, "cached_content_token_count", None)
    total_t = getattr(usage, "total_token_count", None)
    return {
        "model": model_name,
        "model_version": model_ver,
        "call_type": call_type,
        "prompt_tokens": int(prompt_t) if prompt_t is not None else None,
        "output_tokens": int(output_t) if output_t is not None else None,
        "thinking_tokens": int(thinking_t) if thinking_t is not None else None,
        "cached_tokens": int(cached_t) if cached_t is not None else None,
        "total_tokens": int(total_t) if total_t is not None else None,
    }


def is_media_cached(sha256: str, model_name: str) -> bool:
    key = _cache_key(sha256, model_name)
    with _CACHE_LOCK:
        cache = _load_media_cache()
        return key in cache


def observe_media_file(
    media_info: dict[str, str],
    client: LLMClient,
    model_name: str,
    governor: UsageGovernor | None = None,
    estimate_cost_fn: Any = None,
    ledger: ApiAttemptLedger | None = None,
    case_id: str = "media",
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Single-flight, content-hash-cached multimodal observation for a media file."""
    sha = media_info["sha256"]
    ckey = _cache_key(sha, model_name)
    flight_key = (sha, model_name, INSPECTION_PROMPT_VERSION)

    # Fast cache check
    with _CACHE_LOCK:
        cache = _load_media_cache()
        if ckey in cache:
            return cache[ckey], None

    # Single-flight coalescing across concurrent workers (followers do not duplicate failed/timed-out calls)
    is_leader = False
    with _INFLIGHT_LOCK:
        flight = _INFLIGHT.get(flight_key)
        if flight is None:
            flight = {"event": threading.Event(), "error": None}
            _INFLIGHT[flight_key] = flight
            is_leader = True

    if not is_leader:
        if not flight["event"].wait(timeout=120):
            raise TimeoutError(f"Single-flight wait timed out for {media_info['media_path']}")
        if flight["error"] is not None:
            raise flight["error"]
        with _CACHE_LOCK:
            cache = _load_media_cache()
            if ckey in cache:
                obs_copy = dict(cache[ckey])
                obs_copy["ad_id"] = media_info["ad_id"]
                obs_copy["media_path"] = media_info["media_path"]
                return obs_copy, None
        raise RuntimeError(f"Media observation missing after leader completion for {media_info['media_path']}")

    try:
        # Double-check cache in case leader just finished
        with _CACHE_LOCK:
            cache = _load_media_cache()
            if ckey in cache:
                obs_copy = dict(cache[ckey])
                obs_copy["ad_id"] = media_info["ad_id"]
                obs_copy["media_path"] = media_info["media_path"]
                return obs_copy, None

        path = Path(media_info["abs_path"])
        ext = media_info["ext"]
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/png" if ext == ".png" else "video/mp4")
        data = path.read_bytes()

        est_tok, est_cost = compute_conservative_reservation(
            model_name, len(MEDIA_INSPECTION_PROMPT), [len(data)], max_output_tokens=MEDIA_MAX_OUTPUT_TOKENS, thinking_budget=MEDIA_THINKING_BUDGET
        )
        res = governor.reserve(est_tokens=est_tok, est_cost_usd=est_cost, model=model_name) if governor else None
        attempt_id = (
            ledger.record_start(
                case_id=case_id,
                model=model_name,
                operation_type="media_inspection",
                attempt_number=1,
                reserved_tokens=est_tok,
                reserved_cost_usd=est_cost,
            )
            if ledger is not None
            else None
        )
        try:
            caps = client.capabilities(model_name)
            is_video = mime.startswith("video/")
            if (is_video and not caps.video) or (not is_video and not caps.images):
                raise UnsupportedModalityError(
                    f"Provider '{client.provider_name}' model '{model_name}' does not support {mime}."
                )
            resp = client.inspect_media(
                prompt=MEDIA_INSPECTION_PROMPT,
                media_bytes=data,
                mime_type=mime,
                model=model_name,
                max_output_tokens=MEDIA_MAX_OUTPUT_TOKENS,
                thinking_budget=MEDIA_THINKING_BUDGET,
            )
            usage = resp.usage.to_engine_dict()
            usage.update({"model": model_name, "provider": client.provider_name, "operation": "media_inspection"})
            if governor and res is not None:
                cost = estimate_cost_fn(usage) if estimate_cost_fn else usage.get("estimated_cost_usd")
                governor.reconcile(res, usage, actual_cost_usd=cost, failed=False)
            if ledger is not None:
                ledger.record_attempt(
                    attempt_id=attempt_id,
                    case_id=case_id,
                    provider=client.provider_name,
                    model=model_name,
                    operation_type="media_inspection",
                    attempt_number=1,
                    final_status="success",
                    usage=usage,
                    reserved_tokens=est_tok,
                    reserved_cost_usd=est_cost,
                )
        except Exception as exc:
            flight["error"] = exc
            cat, _, _ = classify_exception(exc)
            if governor and res is not None:
                governor.reconcile(res, None, actual_cost_usd=None, failed=True)
            if ledger is not None:
                ledger.record_attempt(
                    attempt_id=attempt_id,
                    case_id=case_id,
                    model=model_name,
                    operation_type="media_inspection",
                    attempt_number=1,
                    final_status="failed",
                    usage=None,
                    reserved_tokens=est_tok,
                    reserved_cost_usd=est_cost,
                    error_category=cat,
                )
            if cat in FATAL_ERROR_CATEGORIES:
                if governor:
                    governor.signal_fatal(f"{cat}: {str(exc)[:180]}")
                raise FatalApiError(str(exc)) from exc
            raise

        obs = {
            "sha256": sha,
            "model": model_name,
            "prompt_version": INSPECTION_PROMPT_VERSION,
            "media_path": media_info["media_path"],
            "ad_id": media_info["ad_id"],
            "observation": (resp.text or "").strip(),
        }
        with _CACHE_LOCK:
            cache = _load_media_cache()
            cache[ckey] = obs
            _save_media_cache(cache)
        return obs, usage
    finally:
        if is_leader:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(flight_key, None)
            flight["event"].set()


def select_relevant_media_files(ctx: dict[str, Any]) -> list[dict[str, str]]:
    """Select only relevant campaign/peer media files, avoiding irrelevant peer media."""
    q = ctx["request"]["question"].lower()
    active_ids = {d["ad_id"] for d in ctx["deliveries"]}
    peer_kws = ("peer", "competitor", "benchmark", "similar", "new ad", "new creative", "brief", "idea")
    include_peer = any(k in q for k in peer_kws)

    selected: list[dict[str, str]] = []
    for mf in ctx["media_files"]:
        if mf["ad_id"] in active_ids:
            selected.append(mf)
        elif include_peer and mf["ad_source"] == "peer":
            selected.append(mf)
    return selected


class CaseToolbox:
    """Session-scoped toolset for a single case, recording all retrieval calls in a trace."""

    def __init__(
        self,
        ctx: dict[str, Any],
        client: LLMClient | None = None,
        model_name: str = "gemini-2.5-flash",
        governor: UsageGovernor | None = None,
        estimate_cost_fn: Any = None,
        ledger: ApiAttemptLedger | None = None,
    ) -> None:
        self.ctx = ctx
        self.client = client
        self.model_name = model_name
        self.governor = governor
        self.estimate_cost_fn = estimate_cost_fn
        self.ledger = ledger
        self.tool_calls: list[dict[str, Any]] = []
        self.retrieved_source_ids: set[str] = set()
        self.extra_usages: list[dict[str, Any]] = []
        self.media_cache_hits: int = 0

    def _record(self, tool_name: str, args: dict[str, Any], source_ids: list[str]) -> None:
        self.retrieved_source_ids.update(source_ids)
        self.tool_calls.append({"tool": tool_name, "args": args, "retrieved_ids": sorted(set(source_ids))})

    def get_campaign_brief(self) -> dict[str, Any]:
        brief = self.ctx.get("campaign_brief", {})
        sids = [brief["file"]] if brief.get("file") else []
        self._record("get_campaign_brief", {}, sids)
        return brief

    def get_scopes_and_limits(self) -> dict[str, Any]:
        scopes = self.ctx["scopes"]
        limits = [d["ad_limit"] for d in self.ctx["deliveries"] if d.get("ad_limit")]
        sids = [s["scope_id"] for s in scopes] + [l["limit_id"] for l in limits]
        self._record("get_scopes_and_limits", {}, sids)
        return {"scopes": scopes, "ad_limits": limits}

    def get_performance_metrics(self) -> dict[str, Any]:
        agg = self.ctx["aggregated_pairs"]
        dels = self.ctx["deliveries"]
        sids: list[str] = []
        for d in dels:
            sids.append(d["delivery_id"])
            sids.extend(o["report_id"] for o in d.get("outcomes", []))
            sids.extend(sr["report_id"] for sr in d.get("secondary_reports", []))
        self._record("get_performance_metrics", {}, sids)
        return {"aggregated_pairs": agg, "deliveries": dels}

    def get_ab_comparisons(self) -> dict[str, Any]:
        comps = self.ctx.get("reconstructed_ab_tests", {})
        sids = list(comps.keys())
        for c in comps.values():
            for arm in c.get("arms", []):
                sids.append(arm["arm_id"])
                sids.extend(arm.get("delivery_ids", []))
        self._record("get_ab_comparisons", {}, sids)
        return comps

    def inspect_creative_and_media(self, ad_ids: list[str] | None = None) -> dict[str, Any]:
        target = set(ad_ids) if ad_ids else {a["ad_id"] for a in self.ctx["ads"]}
        ads = [a for a in self.ctx["ads"] if a["ad_id"] in target]
        video_segs = {
            d["delivery_id"]: d["video_segments"]
            for d in self.ctx["deliveries"] + self.ctx["peer_deliveries"]
            if d["ad_id"] in target and d["video_segments"]
        }
        peer_dels = [d for d in self.ctx["peer_deliveries"] if d["ad_id"] in target]

        relevant_media = [mf for mf in select_relevant_media_files(self.ctx) if mf["ad_id"] in target]
        media_obs: list[dict[str, Any]] = []
        if self.client is not None:
            case_id = self.ctx["request"]["case_id"]
            for mf in relevant_media:
                obs, usage = observe_media_file(
                    mf,
                    self.client,
                    self.model_name,
                    governor=self.governor,
                    estimate_cost_fn=self.estimate_cost_fn,
                    ledger=self.ledger,
                    case_id=case_id,
                )
                # Bind current ad/delivery context without transferring another ad's approval/copy
                ad_dels = [d for d in self.ctx["deliveries"] if d["ad_id"] == mf["ad_id"]]
                obs_bound = dict(obs)
                obs_bound["ad_id"] = mf["ad_id"]
                obs_bound["media_path"] = mf["media_path"]
                obs_bound["scope_ids"] = sorted({d["scope_id"] for d in ad_dels})
                obs_bound["delivery_ids"] = [d["delivery_id"] for d in ad_dels]
                obs_bound["served_duration_ms"] = max(
                    (d["served_duration_ms"] for d in ad_dels if d.get("served_duration_ms") is not None),
                    default=None,
                )
                media_obs.append(obs_bound)
                if usage is None:
                    self.media_cache_hits += 1
                else:
                    self.extra_usages.append(usage)

        sids = [a["ad_id"] for a in ads] + [d["delivery_id"] for d in peer_dels]
        for segs in video_segs.values():
            sids.extend(s["segment_report_id"] for s in segs)
        self._record("inspect_creative_and_media", {"ad_ids": sorted(target)}, sids)
        return {
            "ads": ads,
            "video_segment_metrics": video_segs,
            "peer_deliveries": peer_dels,
            "media_observations": media_obs,
        }
