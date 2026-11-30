"""Trí nhớ Sống 3 Chiều (Recency × Relevance × Importance) & Bộ lọc Chú ý Sinh lý (Gate G2).

Triển khai theo Hiến pháp ``AGENTSOCIETY-HUMANITY-CHARTER-V1.1``:
- Sửa dứt điểm lỗi đảo chiều ``Recency`` trong mã Smallville 2023 bằng hàm suy giảm
  theo thời gian thực giả lập ``exp(-lambda * delta_hours)``.
- Lưu cache vector embedding theo khóa ``(item_id, text_sha256)`` tại
  ``memory/embeddings.jsonl`` để tối ưu chi phí; khi thiếu khóa/mạng tự chuyển
  minh bạch sang ``lexical_bm25_fallback`` (tuyệt đối không fallback âm thầm).
- Chuẩn hóa ``REPLAY_STRICT``: không dùng thời gian wall-clock trong tính điểm hay prompt.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import os
import re
import unicodedata
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import httpx
import numpy as np
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

EMBEDDINGS_REL_PATH = "memory/embeddings.jsonl"
ATTENTION_EVENTS_REL_PATH = "state/attention_events.jsonl"

_VI_SPECIAL_MAP = str.maketrans({"đ": "d", "Đ": "D"})
_TOKEN_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ]+(?:[./-][0-9a-zA-Z]+)*", re.UNICODE)
_URGENT_SIGNAL_WORDS = (
    "lỗi",
    "error",
    "403",
    "500",
    "khẩn",
    "cảnh báo",
    "từ chối",
    "thất bại",
    "xung đột",
    "mất",
    "hỏng",
    "kẹt",
    "cháy",
    "rò rỉ",
    "tranh cãi",
    "sự cố",
    "khiếu nại",
    "tắc",
    "failed",
    "blocked",
    "urgent",
)


class MemoryRetrievalWeights(BaseModel):
    """Trọng số kết hợp 3 chiều theo thiết kế Smallville có thể cấu hình."""

    recency: float = Field(default=0.5, ge=0.0, le=10.0)
    relevance: float = Field(default=3.0, ge=0.0, le=10.0)
    importance: float = Field(default=2.0, ge=0.0, le=10.0)
    decay_lambda_per_hour: float = Field(default=0.035, ge=0.0, le=5.0)


class ScoredMemoryItem(BaseModel):
    """Kết quả truy xuất trí nhớ kèm điểm thành phần minh bạch trên cả 3 trục."""

    item_id: str
    source_kind: str = "episode"
    text: str
    type: str = "observation"
    step_index: int = 0
    sim_time: str = ""
    last_accessed: str = ""
    importance: float = 0.5
    recency_raw: float = 1.0
    relevance_raw: float = 0.0
    importance_raw: float = 0.5
    recency_score: float = 1.0
    relevance_score: float = 0.0
    importance_score: float = 0.5
    final_score: float = 0.0
    retrieval_mode: str = "hybrid_3d_embedding"
    evidence_steps: list[int] = Field(default_factory=list)
    depth: int = 0
    record: dict[str, Any] = Field(default_factory=dict)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


_DT_PARSE_CACHE: OrderedDict[str, datetime | None] = OrderedDict()


def _parse_sim_dt(val: str | datetime | None) -> datetime | None:
    if isinstance(val, datetime):
        return val.astimezone(UTC) if val.tzinfo else val.replace(tzinfo=UTC)
    raw = str(val or "").strip()
    if not raw:
        return None
    if raw in _DT_PARSE_CACHE:
        return _DT_PARSE_CACHE[raw]
    norm = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(norm)
        parsed: datetime | None = dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        parsed = None
    _DT_PARSE_CACHE[raw] = parsed
    while len(_DT_PARSE_CACHE) > 4096:
        _DT_PARSE_CACHE.popitem(last=False)
    return parsed


def _compute_recency(
    sim_time: datetime | str | None,
    last_accessed: datetime | str | None,
    decay_lambda: float,
) -> float:
    """Tính độ gần đây ``exp(-lambda * delta_hours)`` — gần hiện tại luôn cao hơn."""
    sim_dt = _parse_sim_dt(sim_time)
    acc_dt = _parse_sim_dt(last_accessed)
    if sim_dt is None or acc_dt is None:
        return 1.0 if sim_dt is not None and acc_dt is None else 0.5
    delta_hours = max(0.0, (sim_dt - acc_dt).total_seconds() / 3600.0)
    return float(math.exp(-max(0.0, decay_lambda) * delta_hours))


def _minmax_normalize(values: list[float]) -> list[float]:
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    if hi - lo < 1e-9:
        return [max(0.0, min(1.0, float(v))) for v in values]
    span = hi - lo
    return [max(0.0, min(1.0, (float(v) - lo) / span)) for v in values]


def _strip_vi_diacritics(text: str) -> str:
    s = str(text or "").translate(_VI_SPECIAL_MAP)
    nfd = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").lower()


def _tokenize_vi(text: str) -> list[str]:
    raw_tokens = [m.group(0).lower() for m in _TOKEN_RE.finditer(str(text or ""))]
    base_tokens: list[str] = []
    seen_words: list[str] = []
    for tok in raw_tokens:
        if len(tok) < 2 and not tok.isdigit():
            continue
        base_tokens.append(tok)
        seen_words.append(tok)
        stripped = _strip_vi_diacritics(tok)
        if stripped and stripped != tok:
            base_tokens.append(stripped)
    # Word bigrams (both original lowercase and diacritic-stripped) for phrase fidelity
    stripped_words = [_strip_vi_diacritics(w) for w in seen_words]
    for i in range(len(seen_words) - 1):
        base_tokens.append(f"{seen_words[i]}_{seen_words[i + 1]}")
        sw1, sw2 = stripped_words[i], stripped_words[i + 1]
        if sw1 and sw2:
            base_tokens.append(f"{sw1}_{sw2}")
    return base_tokens


_DOC_BM25_CACHE: OrderedDict[str, tuple[dict[str, int], int, str]] = OrderedDict()


def _cached_doc_tf(doc: str) -> tuple[dict[str, int], int, str]:
    sha = _sha256_text(doc)
    hit = _DOC_BM25_CACHE.get(sha)
    if hit is not None:
        _DOC_BM25_CACHE.move_to_end(sha)
        return hit
    tokens = _tokenize_vi(doc)
    tf: dict[str, int] = {}
    for tok in tokens:
        tf[tok] = tf.get(tok, 0) + 1
    entry = (tf, len(tokens), _strip_vi_diacritics(doc))
    _DOC_BM25_CACHE[sha] = entry
    while len(_DOC_BM25_CACHE) > 4096:
        _DOC_BM25_CACHE.popitem(last=False)
    return entry


def _bm25_scores(query: str, docs: list[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    if not docs or not str(query or "").strip():
        return [0.0 for _ in docs]
    q_tokens = _tokenize_vi(query)
    if not q_tokens:
        return [0.0 for _ in docs]

    doc_entries = [_cached_doc_tf(d) for d in docs]
    n_docs = len(doc_entries)
    avgdl = sum(entry[1] for entry in doc_entries) / max(1, n_docs)
    if avgdl <= 0:
        return [0.0 for _ in docs]

    q_unique = list(dict.fromkeys(q_tokens))
    df: dict[str, int] = {}
    for tf, _, _ in doc_entries:
        for qt in q_unique:
            if qt in tf:
                df[qt] = df.get(qt, 0) + 1

    idf_map = {
        qt: math.log(1.0 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
        for qt in q_tokens
    }
    q_norm = _strip_vi_diacritics(query).strip()
    check_sub = len(q_norm) >= 4

    raw_scores: list[float] = []
    for tf, dl, doc_norm in doc_entries:
        if dl <= 0:
            raw_scores.append(0.0)
            continue
        score = 0.0
        dl_norm = k1 * (1.0 - b + b * (dl / avgdl))
        for qt in q_tokens:
            freq = tf.get(qt)
            if freq:
                score += idf_map[qt] * (freq * (k1 + 1.0)) / max(1e-9, freq + dl_norm)
        if check_sub and q_norm in doc_norm:
            score += 2.0
        raw_scores.append(score)

    hi = max(raw_scores) if raw_scores else 0.0
    if hi <= 1e-9:
        return [0.0 for _ in raw_scores]
    return [max(0.0, min(1.0, s / hi)) for s in raw_scores]


def _normalize_vector(vec: list[float] | np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vec, dtype=np.float32)
    if arr.ndim != 1 or arr.size == 0:
        return None
    norm = float(np.linalg.norm(arr))
    if not math.isfinite(norm) or norm <= 1e-9:
        return None
    return arr / norm


def _resolve_embedding_settings() -> tuple[str | None, str, str, int]:
    mode_flag = (os.getenv("AGENTSOCIETY_EMBEDDING_MODE") or "").strip().lower()
    if mode_flag in {"disabled", "off", "lexical", "bm25"}:
        return None, "", "", 0
    api_key = (
        os.getenv("AGENTSOCIETY_EMBEDDING_API_KEY")
        or os.getenv("AGENTSOCIETY_LLM_API_KEY")
        or ""
    ).strip()
    if not api_key:
        return None, "", "", 0
    api_base = (
        os.getenv("AGENTSOCIETY_EMBEDDING_API_BASE")
        or os.getenv("AGENTSOCIETY_LLM_API_BASE")
        or "https://api.openai.com/v1"
    ).strip()
    model = (os.getenv("AGENTSOCIETY_EMBEDDING_MODEL") or "text-embedding-3-large").strip()
    raw_dims = (os.getenv("AGENTSOCIETY_EMBEDDING_DIMS") or "1024").strip()
    try:
        dims = int(raw_dims)
    except ValueError:
        dims = 1024
    return api_key, api_base.rstrip("/"), model, dims


class EmbeddingCache:
    """Bộ nhớ đệm vector tại ``memory/embeddings.jsonl`` gắn theo ``(item_id, text_sha256)``."""

    def __init__(
        self,
        workspace_root: Path | None = None,
        *,
        embed_fn: Callable[[list[str]], Any] | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root) if workspace_root is not None else None
        self._embed_fn = embed_fn
        self._item_vectors: dict[tuple[str, str, str], np.ndarray] = {}
        self._query_vectors: OrderedDict[tuple[str, str, int], np.ndarray] = OrderedDict()
        self._loaded_disk = False

    @property
    def cache_path(self) -> Path | None:
        if self.workspace_root is None:
            return None
        return self.workspace_root / EMBEDDINGS_REL_PATH

    def _load_from_disk(self) -> None:
        if self._loaded_disk:
            return
        self._loaded_disk = True
        path = self.cache_path
        if path is None or not path.is_file():
            return
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        for raw in lines:
            ln = raw.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            item_id = str(rec.get("item_id") or "").strip()
            sha = str(rec.get("text_sha256") or "").strip()
            model = str(rec.get("model") or "").strip()
            vec = rec.get("vector")
            if not item_id or not sha or not isinstance(vec, list):
                continue
            normed = _normalize_vector(vec)
            if normed is not None:
                self._item_vectors[(item_id, sha, model)] = normed

    def _append_to_disk(self, rows: list[dict[str, Any]]) -> None:
        path = self.cache_path
        if path is None or not rows:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            logger.debug("Failed appending embeddings cache at %s", path, exc_info=True)

    def _model_signature(self) -> tuple[bool, str | None, str, str, int]:
        if self._embed_fn is not None:
            return True, None, "", "custom_embed_fn", 0
        api_key, api_base, model, dims = _resolve_embedding_settings()
        if not api_key or not api_base or not model:
            return False, None, "", "", 0
        return True, api_key, api_base, model, dims

    async def _acall_embed_api(self, texts: list[str]) -> list[list[float]] | None:
        if not texts:
            return []
        if self._embed_fn is not None:
            res = self._embed_fn(texts)
            if inspect.isawaitable(res):
                res = await res
            return list(res) if res is not None else None

        ok, api_key, api_base, model, dims = self._model_signature()
        if not ok or not api_key:
            return None

        out: list[list[float]] = []
        batch_size = 64
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                for i in range(0, len(texts), batch_size):
                    chunk = texts[i : i + batch_size]
                    payload: dict[str, Any] = {"model": model, "input": chunk}
                    if dims > 0 and model.startswith("text-embedding-3"):
                        payload["dimensions"] = dims
                    resp = await client.post(
                        f"{api_base}/embeddings",
                        headers=headers,
                        json=payload,
                    )
                    if resp.status_code >= 400:
                        logger.warning(
                            "Embedding API HTTP %s: %s",
                            resp.status_code,
                            resp.text[:200],
                        )
                        return None
                    body = resp.json()
                    data = sorted(
                        list(body.get("data") or []),
                        key=lambda d: int(d.get("index", 0)),
                    )
                    if len(data) != len(chunk):
                        return None
                    out.extend(list(d.get("embedding") or []) for d in data)
        except Exception as exc:
            logger.warning("Embedding API call failed, using lexical fallback: %s", exc)
            return None
        return out

    def _call_embed_api_sync(self, texts: list[str]) -> list[list[float]] | None:
        if not texts:
            return []
        if self._embed_fn is not None:
            res = self._embed_fn(texts)
            if inspect.isawaitable(res):
                raise RuntimeError("Sync embedding path received coroutine embed_fn")
            return list(res) if res is not None else None

        ok, api_key, api_base, model, dims = self._model_signature()
        if not ok or not api_key:
            return None

        out: list[list[float]] = []
        batch_size = 64
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=20.0) as client:
                for i in range(0, len(texts), batch_size):
                    chunk = texts[i : i + batch_size]
                    payload: dict[str, Any] = {"model": model, "input": chunk}
                    if dims > 0 and model.startswith("text-embedding-3"):
                        payload["dimensions"] = dims
                    resp = client.post(
                        f"{api_base}/embeddings",
                        headers=headers,
                        json=payload,
                    )
                    if resp.status_code >= 400:
                        logger.warning(
                            "Embedding API sync HTTP %s: %s",
                            resp.status_code,
                            resp.text[:200],
                        )
                        return None
                    body = resp.json()
                    data = sorted(
                        list(body.get("data") or []),
                        key=lambda d: int(d.get("index", 0)),
                    )
                    if len(data) != len(chunk):
                        return None
                    out.extend(list(d.get("embedding") or []) for d in data)
        except Exception as exc:
            logger.warning("Embedding API sync failed, using lexical fallback: %s", exc)
            return None
        return out

    def _cache_query(self, q_sha: str, model: str, dims: int, vec: np.ndarray) -> None:
        key = (q_sha, model, dims)
        self._query_vectors[key] = vec
        self._query_vectors.move_to_end(key)
        while len(self._query_vectors) > 256:
            self._query_vectors.popitem(last=False)

    async def aget_query_and_candidate_vectors(
        self,
        query: str,
        items: list[tuple[str, str]],
    ) -> tuple[np.ndarray | None, dict[str, np.ndarray], str]:
        """Trả ``(query_vec, {item_id: vec}, mode)``; tự cache vector mới xuống đĩa."""
        ok, _, _, model, dims = self._model_signature()
        if not ok:
            return None, {}, "lexical_bm25_fallback"

        self._load_from_disk()
        q_sha = _sha256_text(query)
        q_vec = self._query_vectors.get((q_sha, model, dims))

        resolved: dict[str, np.ndarray] = {}
        missing_texts: list[str] = []
        missing_meta: list[tuple[str, str]] = []
        if q_vec is None:
            missing_texts.append(query)
            missing_meta.append(("__query__", q_sha))

        seen_missing: set[tuple[str, str]] = set()
        for item_id, text in items:
            sha = _sha256_text(text)
            ckey = (item_id, sha, model)
            cached = self._item_vectors.get(ckey)
            if cached is not None:
                resolved[item_id] = cached
            elif (item_id, sha) not in seen_missing:
                seen_missing.add((item_id, sha))
                missing_texts.append(text)
                missing_meta.append((item_id, sha))

        if missing_texts:
            raw_vecs = await self._acall_embed_api(missing_texts)
            if raw_vecs is None or len(raw_vecs) != len(missing_meta):
                return None, {}, "lexical_bm25_fallback"
            disk_rows: list[dict[str, Any]] = []
            for (mid, msha), raw_v in zip(missing_meta, raw_vecs, strict=True):
                normed = _normalize_vector(raw_v)
                if normed is None:
                    return None, {}, "lexical_bm25_fallback"
                if mid == "__query__":
                    q_vec = normed
                    self._cache_query(q_sha, model, dims, normed)
                else:
                    self._item_vectors[(mid, msha, model)] = normed
                    resolved[mid] = normed
                    disk_rows.append(
                        {
                            "item_id": mid,
                            "text_sha256": msha,
                            "model": model,
                            "dims": int(len(normed)),
                            "vector": [round(float(x), 7) for x in normed.tolist()],
                        }
                    )
            self._append_to_disk(disk_rows)

        if q_vec is None:
            return None, {}, "lexical_bm25_fallback"
        return q_vec, resolved, "hybrid_3d_embedding"

    def get_query_and_candidate_vectors_sync(
        self,
        query: str,
        items: list[tuple[str, str]],
    ) -> tuple[np.ndarray | None, dict[str, np.ndarray], str]:
        """Phiên bản đồng bộ của ``aget_query_and_candidate_vectors``."""
        ok, _, _, model, dims = self._model_signature()
        if not ok:
            return None, {}, "lexical_bm25_fallback"

        self._load_from_disk()
        q_sha = _sha256_text(query)
        q_vec = self._query_vectors.get((q_sha, model, dims))

        resolved: dict[str, np.ndarray] = {}
        missing_texts: list[str] = []
        missing_meta: list[tuple[str, str]] = []
        if q_vec is None:
            missing_texts.append(query)
            missing_meta.append(("__query__", q_sha))

        seen_missing: set[tuple[str, str]] = set()
        for item_id, text in items:
            sha = _sha256_text(text)
            ckey = (item_id, sha, model)
            cached = self._item_vectors.get(ckey)
            if cached is not None:
                resolved[item_id] = cached
            elif (item_id, sha) not in seen_missing:
                seen_missing.add((item_id, sha))
                missing_texts.append(text)
                missing_meta.append((item_id, sha))

        if missing_texts:
            raw_vecs = self._call_embed_api_sync(missing_texts)
            if raw_vecs is None or len(raw_vecs) != len(missing_meta):
                return None, {}, "lexical_bm25_fallback"
            disk_rows: list[dict[str, Any]] = []
            for (mid, msha), raw_v in zip(missing_meta, raw_vecs, strict=True):
                normed = _normalize_vector(raw_v)
                if normed is None:
                    return None, {}, "lexical_bm25_fallback"
                if mid == "__query__":
                    q_vec = normed
                    self._cache_query(q_sha, model, dims, normed)
                else:
                    self._item_vectors[(mid, msha, model)] = normed
                    resolved[mid] = normed
                    disk_rows.append(
                        {
                            "item_id": mid,
                            "text_sha256": msha,
                            "model": model,
                            "dims": int(len(normed)),
                            "vector": [round(float(x), 7) for x in normed.tolist()],
                        }
                    )
            self._append_to_disk(disk_rows)

        if q_vec is None:
            return None, {}, "lexical_bm25_fallback"
        return q_vec, resolved, "hybrid_3d_embedding"


class HybridMemoryRetriever:
    """Bộ truy xuất 3 chiều (Recency × Relevance × Importance) cho episodes và reflections."""

    def __init__(
        self,
        workspace_root: Path | None = None,
        *,
        weights: MemoryRetrievalWeights | None = None,
        embed_cache: EmbeddingCache | None = None,
        embed_fn: Callable[[list[str]], Any] | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root) if workspace_root is not None else None
        self.weights = weights or MemoryRetrievalWeights()
        self.embed_cache = embed_cache or EmbeddingCache(workspace_root, embed_fn=embed_fn)

    @staticmethod
    def _candidate_search_text(item: dict[str, Any]) -> str:
        text = str(item.get("text") or "").strip()
        kws = item.get("keywords")
        if isinstance(kws, list) and kws:
            kw_txt = " ".join(str(k).strip() for k in kws if str(k).strip())
            if kw_txt:
                return f"{text} [{kw_txt}]"
        target = str(item.get("target_entity") or "").strip()
        if target:
            return f"{text} ({target})"
        return text

    @staticmethod
    def _substring_retrieve(
        query: str,
        candidates: list[dict[str, Any]],
        *,
        limit: int,
    ) -> tuple[list[ScoredMemoryItem], str]:
        q = str(query or "").strip().lower()
        if not q or not candidates:
            return [], "substring"
        matched: list[ScoredMemoryItem] = []
        for item in reversed(candidates):
            hay = json.dumps(item, ensure_ascii=False).lower()
            if q in hay:
                matched.append(
                    ScoredMemoryItem(
                        item_id=str(item.get("id") or ""),
                        source_kind=str(item.get("_source_kind") or item.get("source_kind") or "episode"),
                        text=str(item.get("text") or ""),
                        type=str(item.get("type") or item.get("kind") or "observation"),
                        step_index=int(item.get("step_index") or item.get("step_count") or 0),
                        sim_time=str(item.get("time") or item.get("sim_time") or ""),
                        last_accessed=str(item.get("last_accessed") or item.get("time") or item.get("sim_time") or ""),
                        importance=max(0.0, min(1.0, float(item.get("importance") or 0.5))),
                        recency_raw=1.0,
                        relevance_raw=1.0,
                        importance_raw=max(0.0, min(1.0, float(item.get("importance") or 0.5))),
                        recency_score=1.0,
                        relevance_score=1.0,
                        importance_score=max(0.0, min(1.0, float(item.get("importance") or 0.5))),
                        final_score=1.0,
                        retrieval_mode="substring",
                        evidence_steps=[
                            int(s) for s in (item.get("evidence_steps") or []) if isinstance(s, int)
                        ]
                        or (
                            [int(item.get("step_index") or item.get("step_count") or 0)]
                            if (item.get("step_index") or item.get("step_count"))
                            else []
                        ),
                        depth=int(item.get("depth") or 0),
                        record=dict(item),
                    )
                )
                if len(matched) >= limit:
                    break
        return matched, "substring"

    def _score_candidates(
        self,
        *,
        query: str,
        active_candidates: list[dict[str, Any]],
        docs: list[str],
        q_vec: np.ndarray | None,
        cand_vecs: dict[str, np.ndarray],
        mode: str,
        sim_time: datetime | None,
        weights: MemoryRetrievalWeights,
        last_accessed_map: dict[str, str] | None,
        limit: int,
    ) -> list[ScoredMemoryItem]:
        bm25 = _bm25_scores(query, docs)
        cosines: list[float] = [0.0 for _ in active_candidates]
        if q_vec is not None and mode == "hybrid_3d_embedding":
            valid_indices: list[int] = []
            valid_mats: list[np.ndarray] = []
            for idx, item in enumerate(active_candidates):
                iid = str(item.get("id") or "")
                v = cand_vecs.get(iid)
                if v is not None and v.shape == q_vec.shape:
                    valid_indices.append(idx)
                    valid_mats.append(v)
            if valid_mats:
                mat = np.vstack(valid_mats)
                dots = mat @ q_vec
                for pos, raw_cos in zip(valid_indices, dots.tolist(), strict=True):
                    cosines[pos] = max(0.0, float(raw_cos))

        ref_time = _parse_sim_dt(sim_time)
        if ref_time is None:
            parsed_times = [
                _parse_sim_dt(item.get("time") or item.get("sim_time"))
                for item in active_candidates
            ]
            non_null = [dt for dt in parsed_times if dt is not None]
            ref_time = max(non_null) if non_null else datetime(2026, 1, 1, tzinfo=UTC)

        recency_raws: list[float] = []
        relevance_raws: list[float] = []
        importance_raws: list[float] = []
        last_acc_strs: list[str] = []

        for idx, item in enumerate(active_candidates):
            iid = str(item.get("id") or "")
            override_acc = (last_accessed_map or {}).get(iid)
            created_str = str(item.get("time") or item.get("sim_time") or "")
            acc_str = str(override_acc or item.get("last_accessed") or created_str)
            acc_dt = _parse_sim_dt(acc_str) or _parse_sim_dt(created_str) or ref_time
            rec_raw = _compute_recency(ref_time, acc_dt, weights.decay_lambda_per_hour)

            if mode == "hybrid_3d_embedding":
                rel_raw = 0.85 * cosines[idx] + 0.15 * bm25[idx]
            else:
                rel_raw = bm25[idx]

            try:
                imp_raw = max(0.0, min(1.0, float(item.get("importance", 0.5))))
            except (TypeError, ValueError):
                imp_raw = 0.5

            recency_raws.append(rec_raw)
            relevance_raws.append(rel_raw)
            importance_raws.append(imp_raw)
            last_acc_strs.append(acc_str)

        rec_norm = _minmax_normalize(recency_raws)
        rel_norm = _minmax_normalize(relevance_raws)
        imp_norm = _minmax_normalize(importance_raws)

        denom = max(1e-9, weights.recency + weights.relevance + weights.importance)
        ranked_keys: list[tuple[float, float, int, str, int]] = []
        for idx, item in enumerate(active_candidates):
            final_score = round(
                (
                    weights.recency * rec_norm[idx]
                    + weights.relevance * rel_norm[idx]
                    + weights.importance * imp_norm[idx]
                )
                / denom,
                4,
            )
            st_idx = int(item.get("step_index") or item.get("step_count") or 0)
            iid = str(item.get("id") or f"idx_{idx}")
            ranked_keys.append(
                (-final_score, -round(relevance_raws[idx], 4), -st_idx, iid, idx)
            )

        ranked_keys.sort()
        top_limit = max(1, int(limit or 10))
        scored: list[ScoredMemoryItem] = []
        for neg_final, _, neg_st, iid, idx in ranked_keys[:top_limit]:
            item = active_candidates[idx]
            st_idx = -neg_st
            ev_steps = [int(s) for s in (item.get("evidence_steps") or []) if isinstance(s, int)]
            if not ev_steps and st_idx > 0:
                ev_steps = [st_idx]
            scored.append(
                ScoredMemoryItem(
                    item_id=iid,
                    source_kind=str(item.get("_source_kind") or item.get("source_kind") or ("reflection" if int(item.get("depth") or 0) >= 1 else "episode")),
                    text=str(item.get("text") or ""),
                    type=str(item.get("type") or item.get("kind") or "observation"),
                    step_index=st_idx,
                    sim_time=str(item.get("time") or item.get("sim_time") or ""),
                    last_accessed=last_acc_strs[idx],
                    importance=round(importance_raws[idx], 4),
                    recency_raw=round(recency_raws[idx], 4),
                    relevance_raw=round(relevance_raws[idx], 4),
                    importance_raw=round(importance_raws[idx], 4),
                    recency_score=round(rec_norm[idx], 4),
                    relevance_score=round(rel_norm[idx], 4),
                    importance_score=round(imp_norm[idx], 4),
                    final_score=-neg_final,
                    retrieval_mode=mode,
                    evidence_steps=ev_steps,
                    depth=int(item.get("depth") or 0),
                    record=dict(item),
                )
            )
        return scored

    async def aretrieve(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        sim_time: datetime | None = None,
        limit: int = 10,
        weights: MemoryRetrievalWeights | None = None,
        last_accessed_map: dict[str, str] | None = None,
        retrieval_mode_override: str | None = None,
        include_superseded: bool = False,
    ) -> tuple[list[ScoredMemoryItem], str]:
        """Truy xuất 3 chiều bất đồng bộ, tự fallback minh bạch sang BM25 khi thiếu API."""
        active_candidates = [
            c
            for c in candidates
            if isinstance(c, dict)
            and str(c.get("text") or "").strip()
            and (include_superseded or not c.get("superseded_by"))
        ]
        if not active_candidates or not str(query or "").strip():
            return [], "substring" if retrieval_mode_override == "substring" else "lexical_bm25_fallback"

        if retrieval_mode_override == "substring":
            return self._substring_retrieve(query, active_candidates, limit=max(1, limit))

        docs = [self._candidate_search_text(c) for c in active_candidates]
        id_doc_pairs = [
            (str(c.get("id") or f"idx_{idx}"), docs[idx])
            for idx, c in enumerate(active_candidates)
        ]
        w = weights or self.weights

        if retrieval_mode_override == "lexical_bm25_fallback":
            q_vec, cand_vecs, mode = None, {}, "lexical_bm25_fallback"
        else:
            q_vec, cand_vecs, mode = await self.embed_cache.aget_query_and_candidate_vectors(
                query, id_doc_pairs
            )

        results = self._score_candidates(
            query=query,
            active_candidates=active_candidates,
            docs=docs,
            q_vec=q_vec,
            cand_vecs=cand_vecs,
            mode=mode,
            sim_time=sim_time,
            weights=w,
            last_accessed_map=last_accessed_map,
            limit=limit,
        )
        return results, mode

    def retrieve_sync(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        sim_time: datetime | None = None,
        limit: int = 10,
        weights: MemoryRetrievalWeights | None = None,
        last_accessed_map: dict[str, str] | None = None,
        retrieval_mode_override: str | None = None,
        include_superseded: bool = False,
    ) -> tuple[list[ScoredMemoryItem], str]:
        """Phiên bản đồng bộ của ``aretrieve``."""
        active_candidates = [
            c
            for c in candidates
            if isinstance(c, dict)
            and str(c.get("text") or "").strip()
            and (include_superseded or not c.get("superseded_by"))
        ]
        if not active_candidates or not str(query or "").strip():
            return [], "substring" if retrieval_mode_override == "substring" else "lexical_bm25_fallback"

        if retrieval_mode_override == "substring":
            return self._substring_retrieve(query, active_candidates, limit=max(1, limit))

        docs = [self._candidate_search_text(c) for c in active_candidates]
        id_doc_pairs = [
            (str(c.get("id") or f"idx_{idx}"), docs[idx])
            for idx, c in enumerate(active_candidates)
        ]
        w = weights or self.weights

        if retrieval_mode_override == "lexical_bm25_fallback":
            q_vec, cand_vecs, mode = None, {}, "lexical_bm25_fallback"
        else:
            q_vec, cand_vecs, mode = self.embed_cache.get_query_and_candidate_vectors_sync(
                query, id_doc_pairs
            )

        results = self._score_candidates(
            query=query,
            active_candidates=active_candidates,
            docs=docs,
            q_vec=q_vec,
            cand_vecs=cand_vecs,
            mode=mode,
            sim_time=sim_time,
            weights=w,
            last_accessed_map=last_accessed_map,
            limit=limit,
        )
        return results, mode


def _extract_stress_fatigue(human_state: dict[str, Any] | None) -> tuple[float, float]:
    if not isinstance(human_state, dict):
        return 0.0, 0.0
    nested = human_state.get("state") if isinstance(human_state.get("state"), dict) else {}
    raw_stress = human_state.get("stress", nested.get("stress", 0.0))
    raw_fatigue = human_state.get("fatigue", nested.get("fatigue", 0.0))
    try:
        stress = max(0.0, min(1.0, float(raw_stress or 0.0)))
    except (TypeError, ValueError):
        stress = 0.0
    try:
        fatigue = max(0.0, min(1.0, float(raw_fatigue or 0.0)))
    except (TypeError, ValueError):
        fatigue = 0.0
    return stress, fatigue


class BoundedPerceptionFilter:
    """Điều biến độ quan trọng theo tâm–sinh lý và thu hẹp băng thông chú ý khi căng thẳng/mệt mỏi."""

    STRESS_THRESHOLD = 0.70
    FATIGUE_THRESHOLD = 0.70

    @classmethod
    def modulate_episode_importance(
        cls,
        episodes: list[dict[str, Any]],
        human_state: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Khuếch đại nhẹ ký ức xung đột/sự cố khi stress hoặc fatigue >= 0.7."""
        if not episodes:
            return []
        stress, fatigue = _extract_stress_fatigue(human_state)
        elevated = stress >= cls.STRESS_THRESHOLD or fatigue >= cls.FATIGUE_THRESHOLD
        out: list[dict[str, Any]] = []
        for ep in episodes:
            if not isinstance(ep, dict):
                continue
            rec = dict(ep)
            try:
                base_imp = max(0.0, min(1.0, float(rec.get("importance", 0.5))))
            except (TypeError, ValueError):
                base_imp = 0.5
            if elevated:
                ep_type = str(rec.get("type") or "observation").strip().lower()
                text_low = str(rec.get("text") or "").lower()
                is_urgent = ep_type in {"conflict", "resolution"} or any(
                    tok in text_low for tok in _URGENT_SIGNAL_WORDS
                )
                if is_urgent:
                    rec["importance"] = round(min(1.0, base_imp + 0.12), 3)
                elif ep_type == "routine":
                    rec["importance"] = round(max(0.10, base_imp - 0.05), 3)
                else:
                    rec["importance"] = round(base_imp, 3)
            out.append(rec)
        return out

    @classmethod
    def _narrow_observe_payload(cls, obs_text: str) -> tuple[str, int]:
        raw = str(obs_text or "").strip()
        if not raw.startswith("{"):
            return obs_text, 0
        try:
            parsed = json.loads(raw)
        except ValueError:
            return obs_text, 0
        if not isinstance(parsed, dict):
            return obs_text, 0

        dropped = 0
        inbox = parsed.get("observe_urban_inbox")
        if isinstance(inbox, dict):
            sigs = inbox.get("building_signals")
            if isinstance(sigs, list) and len(sigs) > 2:
                dropped += len(sigs) - 2
                inbox["building_signals"] = sigs[:2]
            msgs = inbox.get("unread_messages")
            if isinstance(msgs, list) and len(msgs) > 3:
                def _msg_prio(m: Any) -> int:
                    txt = json.dumps(m, ensure_ascii=False).lower() if isinstance(m, dict) else str(m).lower()
                    return 0 if any(tok in txt for tok in _URGENT_SIGNAL_WORDS) else 1
                msgs_sorted = sorted(msgs, key=_msg_prio)
                dropped += len(msgs_sorted) - 3
                inbox["unread_messages"] = msgs_sorted[:3]

        social = parsed.get("observe_social_feed")
        if isinstance(social, dict):
            digest = social.get("digest_top_5")
            if isinstance(digest, list) and len(digest) > 2:
                dropped += len(digest) - 2
                social["digest_top_5"] = digest[:2]
                social["attention_narrowed_social"] = True

        if dropped <= 0:
            return obs_text, 0
        parsed["attention_narrowing_note"] = (
            f"Do căng thẳng/mệt mỏi cao, bạn đang thu hẹp chú ý vào việc khẩn cấp (bỏ qua {dropped} thông tin phụ)."
        )
        return json.dumps(parsed, ensure_ascii=False), dropped

    @classmethod
    def apply_bounded_attention(
        cls,
        observations: list[dict[str, Any]],
        human_state: dict[str, Any] | None,
        *,
        workspace_root: Path | None = None,
        step_count: int = 0,
        sim_time: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Thu hẹp băng thông quan sát khi ``stress >= 0.7`` hoặc ``fatigue >= 0.7``."""
        stress, fatigue = _extract_stress_fatigue(human_state)
        if stress < cls.STRESS_THRESHOLD and fatigue < cls.FATIGUE_THRESHOLD:
            return list(observations), {
                "attention_narrowed": False,
                "stress": round(stress, 3),
                "fatigue": round(fatigue, 3),
                "kept_count": len(observations),
                "dropped_low_priority_count": 0,
            }

        priority_actions = {
            "recovery_notice",
            "human_state_snapshot",
            "soft_routine_disruption",
            "observe",
        }
        filtered: list[dict[str, Any]] = []
        dropped = 0
        for item in observations:
            if not isinstance(item, dict):
                continue
            item_copy = dict(item)
            if str(item_copy.get("action") or "") == "observe":
                new_txt, sub_dropped = cls._narrow_observe_payload(
                    str(item_copy.get("observation") or "")
                )
                item_copy["observation"] = new_txt
                dropped += sub_dropped
            filtered.append(item_copy)

        if len(filtered) > 3:
            prio = [o for o in filtered if str(o.get("action") or "") in priority_actions]
            non_prio = [o for o in filtered if str(o.get("action") or "") not in priority_actions]
            keep_n = max(3, len(prio))
            kept = (prio + non_prio)[:keep_n]
            dropped += max(0, len(filtered) - len(kept))
            filtered = kept

        reason_vi = (
            f"Căng thẳng ({stress:.2f}) / mệt mỏi ({fatigue:.2f}) vượt ngưỡng 0,70 — "
            "nhân vật thu hẹp chú ý vào đầu việc khẩn và dễ bỏ sót chi tiết nền."
        )
        filtered.append(
            {
                "turn": 0,
                "action": "bounded_attention_filter",
                "ok": True,
                "observation": reason_vi,
            }
        )
        meta = {
            "step": int(step_count),
            "sim_time": str(sim_time or ""),
            "attention_narrowed": True,
            "stress": round(stress, 3),
            "fatigue": round(fatigue, 3),
            "kept_count": len(filtered),
            "dropped_low_priority_count": int(dropped),
            "reason_vi": reason_vi,
        }
        if workspace_root is not None:
            try:
                att_path = Path(workspace_root) / ATTENTION_EVENTS_REL_PATH
                att_path.parent.mkdir(parents=True, exist_ok=True)
                with att_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
            except OSError:
                logger.debug("Failed writing attention_events.jsonl", exc_info=True)
        return filtered, meta
