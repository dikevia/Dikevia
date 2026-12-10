"""Optional local ONNX cross-encoder for multilingual legal-source reranking.

The model is never downloaded by the application. Operators must provision the
public model files locally and explicitly enable the feature. Any failure is
handled by the caller, which keeps the deterministic ranking.
"""
from __future__ import annotations

from functools import lru_cache
import logging
import time
from pathlib import Path
import threading
from typing import Any

_RUNTIME_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


class CrossEncoderUnavailable(RuntimeError):
    """Raised when the optional local cross-encoder cannot be used."""


def should_run_cross_encoder(*, globally_enabled: bool, founder_entitled: bool,
                             open_to_all_users: bool = False) -> bool:
    """Fail closed: the feature flag alone never grants a user access.

    ``open_to_all_users`` is an explicit, separate operator decision (the model
    runs locally, so no data leaves the device); it must be True, not merely truthy.
    """
    return globally_enabled is True and (founder_entitled is True or open_to_all_users is True)


def _resolve_padding_token(tokenizer):
    """Honor configured padding, or a single recognized vocabulary pad token."""
    padding = tokenizer.padding
    if padding is not None:
        token = padding.get("pad_token")
        identifier = padding.get("pad_id")
        if (isinstance(token, str) and type(identifier) is int
                and identifier >= 0 and tokenizer.token_to_id(token) == identifier):
            return token, identifier
        raise CrossEncoderUnavailable("Configuration de remplissage incohérente.")
    candidates = [(token, tokenizer.token_to_id(token)) for token in ("[PAD]", "<pad>")]
    candidates = [(token, identifier) for token, identifier in candidates if identifier is not None]
    if len(candidates) != 1:
        raise CrossEncoderUnavailable("Token de remplissage absent ou ambigu.")
    return candidates[0]


@lru_cache(maxsize=2)
def _load_runtime(
    onnx_model_path: str,
    tokenizer_path: str,
    intra_op_threads: int,
):
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise CrossEncoderUnavailable(
            "onnxruntime et tokenizers doivent être installés pour le cross-encoder."
        ) from exc

    model_file = Path(onnx_model_path)
    tokenizer_file = Path(tokenizer_path)
    if not model_file.is_file() or not tokenizer_file.is_file():
        raise CrossEncoderUnavailable(
            "Fichiers ONNX/tokenizer du cross-encoder introuvables."
        )

    try:
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(intra_op_threads))
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        session = ort.InferenceSession(
            str(model_file),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        tokenizer = Tokenizer.from_file(str(tokenizer_file))
        pad_token, pad_id = _resolve_padding_token(tokenizer)
        return session, tokenizer, pad_id, pad_token
    except CrossEncoderUnavailable:
        raise
    except Exception as exc:
        raise CrossEncoderUnavailable(
            "Impossible de charger le modèle local de reranking."
        ) from exc


def _source_passage(source: dict[str, Any]) -> str:
    title = str(source.get("title") or "").strip()
    article = str(source.get("article") or source.get("article_id") or "").strip()
    excerpt = ""
    for key in ("analysis_excerpt", "excerpt", "text", "full_text"):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            excerpt = value.strip()
            break
    if not excerpt:
        return ""
    return "\n".join(part for part in (title, article, excerpt) if part)


def _rank_with_scores(
    sources: list[dict[str, Any]],
    candidate_indices: list[int],
    scores: list[float],
) -> list[dict[str, Any]]:
    if len(candidate_indices) != len(scores):
        raise CrossEncoderUnavailable("Nombre de scores incohérent avec les documents.")
    ranked_indices = [
        index for _, index in sorted(
            zip(scores, candidate_indices),
            key=lambda item: (-float(item[0]), item[1]),
        )
    ]
    selected = set(candidate_indices)
    ordered_indices = ranked_indices + [
        index for index in range(len(sources)) if index not in selected
    ]
    return [sources[index] for index in ordered_indices]


def score_sources_with_cross_encoder(
    sources: list[dict[str, Any]],
    *,
    question: str,
    onnx_model_path: str,
    tokenizer_path: str,
    top_k: int = 30,
    max_length: int = 384,
    intra_op_threads: int = 1,
) -> dict[int, float]:
    """Score the first top_k text-bearing candidates; index in ``sources`` -> score.

    Nothing is filtered or reordered here. Returns {} when there is nothing to score.
    """
    if not isinstance(sources, (list, tuple)):
        return {}
    records = [source for source in sources if isinstance(source, dict)]
    if len(records) < 2 or not str(question or "").strip():
        return {}
    if not onnx_model_path or not tokenizer_path:
        raise CrossEncoderUnavailable("Chemins du modèle et du tokenizer non configurés.")

    limit = max(2, min(100, int(top_k)))
    max_tokens = max(64, min(384, int(max_length)))
    candidate_indices: list[int] = []
    passages: list[str] = []
    for index, source in enumerate(records):
        passage = _source_passage(source)
        if not passage:
            continue
        candidate_indices.append(index)
        passages.append(passage)
        if len(candidate_indices) >= limit:
            break
    if len(candidate_indices) < 2:
        return {}

    started = time.perf_counter()
    with _RUNTIME_LOCK:
        session, tokenizer, pad_id, pad_token = _load_runtime(
            str(onnx_model_path), str(tokenizer_path), max(1, int(intra_op_threads))
        )
        try:
            tokenizer.enable_truncation(max_length=max_tokens)
            tokenizer.enable_padding(pad_id=pad_id, pad_token=pad_token)
            encodings = tokenizer.encode_batch(
                [(str(question), passage) for passage in passages]
            )
        except Exception as exc:
            raise CrossEncoderUnavailable(
                "Échec de la tokenisation des paires question-document."
            ) from exc

    try:
        import numpy as np

        inputs = {item.name: item for item in session.get_inputs()}
        feed: dict[str, Any] = {}
        values = {
            "input_ids": [encoding.ids for encoding in encodings],
            "attention_mask": [encoding.attention_mask for encoding in encodings],
            "token_type_ids": [encoding.type_ids for encoding in encodings],
        }
        for name, value in values.items():
            if name in inputs:
                feed[name] = np.asarray(value, dtype=np.int64)
        if "input_ids" not in feed or "attention_mask" not in feed:
            raise CrossEncoderUnavailable(
                "Le modèle ONNX ne présente pas les entrées attendues."
            )
        outputs = session.run(None, feed)
        if not outputs:
            raise CrossEncoderUnavailable("Le modèle ONNX n'a retourné aucun score.")
        scores_array = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
        if len(scores_array) != len(candidate_indices):
            raise CrossEncoderUnavailable("Le modèle ONNX a retourné un nombre de scores inattendu.")
        if not np.isfinite(scores_array).all():
            raise CrossEncoderUnavailable("Le modèle ONNX a retourné des scores non finis.")
        scores = scores_array.tolist()
    except CrossEncoderUnavailable:
        raise
    except Exception as exc:
        raise CrossEncoderUnavailable("Échec de l'inférence ONNX du cross-encoder.") from exc

    logger.warning("JURIS_CROSS_ENCODER_INFERENCE candidates=%d elapsed_ms=%d",
                len(candidate_indices), int((time.perf_counter() - started) * 1000))
    return dict(zip(candidate_indices, (float(score) for score in scores)))


def rerank_sources_with_cross_encoder(
    sources: list[dict[str, Any]],
    *,
    question: str,
    onnx_model_path: str,
    tokenizer_path: str,
    top_k: int = 30,
    max_length: int = 384,
    intra_op_threads: int = 1,
) -> list[dict[str, Any]]:
    """Rerank only the first top_k text-bearing candidates; never filter evidence."""
    if not isinstance(sources, (list, tuple)):
        return []
    records = [source for source in sources if isinstance(source, dict)]
    scored = score_sources_with_cross_encoder(
        records, question=question, onnx_model_path=onnx_model_path,
        tokenizer_path=tokenizer_path, top_k=top_k, max_length=max_length,
        intra_op_threads=intra_op_threads,
    )
    if not scored:
        return list(records)
    indices = list(scored)
    return _rank_with_scores(records, indices, [scored[index] for index in indices])


CROSS_ENCODER_SCORE_KEY = "cross_encoder_score"


def annotate_cross_encoder_scores(
    sources: list[dict[str, Any]], scores: dict[int, float], *,
    guard_min_score: float | None = None, guard_top_n: int = 3,
) -> int:
    """Record scores on the source dicts; optionally mark the best ones as guard-protected.

    Protection only exempts a source from lexical topic exclusions. Temporal,
    scope, citation-integrity and privacy gates never read this marker.
    Returns the number of protected sources.
    """
    for index, score in scores.items():
        if 0 <= index < len(sources) and isinstance(sources[index], dict):
            sources[index][CROSS_ENCODER_SCORE_KEY] = float(score)
    if guard_min_score is None or guard_top_n < 1:
        return 0
    best = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:guard_top_n]
    protected = 0
    for index, score in best:
        if score >= guard_min_score and 0 <= index < len(sources) and isinstance(sources[index], dict):
            sources[index]["cross_encoder_guard_protected"] = True
            protected += 1
    return protected


def order_by_cross_encoder_scores(
    sources: list[dict[str, Any]], *, preserve_unscored_positions: bool = False,
) -> list[dict[str, Any]] | None:
    """Reuse available scores and optionally keep positions without a comparable score."""
    scored = [i for i, s in enumerate(sources)
              if isinstance(s, dict) and isinstance(s.get(CROSS_ENCODER_SCORE_KEY), (int, float))]
    if len(scored) < 2:
        return None
    ranked = _rank_with_scores(sources, scored, [float(sources[i][CROSS_ENCODER_SCORE_KEY]) for i in scored])
    if not preserve_unscored_positions:
        return ranked
    result = list(sources)
    for position, source in zip(scored, ranked):
        result[position] = source
    return result


def warm_cross_encoder(*, onnx_model_path: str, tokenizer_path: str,
                       max_length: int = 384, intra_op_threads: int = 1) -> None:
    """Load the cached runtime and exercise CPU inference with synthetic text only."""
    rerank_sources_with_cross_encoder(
        [{"excerpt": "Premier passage de test."}, {"excerpt": "Second passage de test."}],
        question="Test local de classement",
        onnx_model_path=onnx_model_path, tokenizer_path=tokenizer_path,
        top_k=2, max_length=max_length, intra_op_threads=intra_op_threads,
    )
