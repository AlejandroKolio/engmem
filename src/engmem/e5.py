"""Offline inference with the pinned quantized multilingual E5 small model."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

from engmem.confined import read_bytes

MODEL = "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"
TOKENIZER = "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"
Vector = tuple[float, ...]


class SemanticError(Exception):
    pass


def _verified(path: Path, digest: str) -> bytes:
    try:
        data = read_bytes(path, 1, limit=128 * 1024**2)
    except OSError as exc:
        raise SemanticError(f"cannot read {path.name} in MODEL_DIR") from exc
    if hashlib.sha256(data).hexdigest() != digest:
        raise SemanticError(f"unexpected {path.name} checksum; see the E5 setup instructions")
    return data


class Encoder:
    def __init__(self, directory: Path):
        tokens = _verified(directory / "tokenizer.json", TOKENIZER)
        model = _verified(directory / "model_quantized.onnx", MODEL)
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        try:
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer

            onnxruntime.disable_telemetry_events()
            self.np = numpy
            self.tokenizer = Tokenizer.from_str(tokens.decode())
            if not hasattr(self.tokenizer, "encode"):
                raise SemanticError("install tokenizers==0.22.2 for --semantic")
            self.session = onnxruntime.InferenceSession(model, providers=["CPUExecutionProvider"])
        except ImportError as exc:
            raise SemanticError("install numpy, onnxruntime and tokenizers==0.22.2 for --semantic") from exc
        except RuntimeError as exc:
            raise SemanticError("could not initialize the E5 CPU runtime") from exc

    def _ids(self, text: str) -> list[int]:
        return self.tokenizer.encode(text, add_special_tokens=False).ids

    def query(self, text: str) -> Vector:
        ids = [0, *self._ids("query: " + text), 2]
        if len(ids) > 512:
            raise SemanticError("shorten the query to fit the 512-token E5 limit")
        return self._embed(ids)

    def passages(self, text: str) -> Iterator[Vector]:
        prefix = [0, *self._ids("passage:")]
        tokens = self._ids(text)
        width = 512 - len(prefix) - 1
        for start in range(0, len(tokens), width - 32):
            yield self._embed([*prefix, *tokens[start:start + width], 2])
            if start + width >= len(tokens):
                break

    def _embed(self, ids: list[int]) -> Vector:
        np = self.np
        inputs = np.array([ids], dtype=np.int64)
        try:
            hidden = self.session.run(None, {
                "input_ids": inputs,
                "attention_mask": np.ones_like(inputs),
                "token_type_ids": np.zeros_like(inputs),
            })[0]
        except Exception as exc:
            raise SemanticError("E5 inference failed") from exc
        pooled = hidden[0].mean(axis=0)
        norm = np.linalg.norm(pooled)
        if not np.isfinite(norm) or norm <= 0:
            raise SemanticError("invalid E5 embedding")
        return tuple((pooled / norm).tolist())
