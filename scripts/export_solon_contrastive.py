#!/usr/bin/env python3
"""Public synthetic contrastive benchmark only, pinned Solon model."""
import argparse
import json
from pathlib import Path

MODEL = "OrdalieTech/Solon-embeddings-base-0.1"
REVISION = "d9cfe58bd70941b8642f2b97c5949041dc829d08"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    items = payload["items"]
    query_ids = {case["query"] for case in payload["cases"]}
    # Model card explicitly recommends a retrieval query prefix, not a passage prefix.
    texts = [("query : " if item["id"] in query_ids else "") + item["text"] for item in items]
    from huggingface_hub import snapshot_download
    from sentence_transformers import SentenceTransformer
    import torch

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    local = snapshot_download(
        repo_id=MODEL, revision=REVISION, token=False,
        allow_patterns=["*.json", "model.safetensors", "sentencepiece.bpe.model", "1_Pooling/config.json"],
        ignore_patterns=["onnx/*", "openvino/*"],
    )
    encoder = SentenceTransformer(
        local, device="cpu", trust_remote_code=False, local_files_only=True,
        model_kwargs={"use_safetensors": True, "attn_implementation": "eager"},
    ).eval()
    vectors = encoder.encode(texts, batch_size=4, normalize_embeddings=True,
                             convert_to_numpy=True, show_progress_bar=False)
    if vectors.shape != (len(items), 768):
        raise RuntimeError("Unexpected Solon vector shape")
    result = {"model": MODEL + "@" + REVISION, "dimensions": 768,
              "items": [dict(item, embedding=vector.tolist()) for item, vector in zip(items, vectors)]}
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
