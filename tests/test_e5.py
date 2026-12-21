import pytest

from engmem.e5 import Encoder, SemanticError


class Tokens:
    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens
        return type("Encoding", (), {"ids": list(range(len(text)))})


def test_every_window_includes_prefix_and_tail(monkeypatch):
    encoder = Encoder.__new__(Encoder)
    encoder.tokenizer = Tokens()
    monkeypatch.setattr(encoder, "_embed", tuple)
    windows = list(encoder.passages("x" * 999 + "y"))
    assert all(len(w) <= 512 and w[:9] == (0, *range(8)) and w[-1] == 2 for w in windows)
    assert windows[-1][-2] == 999
    with pytest.raises(SemanticError):
        encoder.query("x" * 512)


def test_runtime_telemetry_disabled_before_import(monkeypatch, tmp_path):
    import builtins
    import os

    original = builtins.__import__

    def observe(name, *args, **kwargs):
        if name == "onnxruntime":
            assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
            raise ImportError
        if name == "numpy":
            return object()
        return original(name, *args, **kwargs)

    monkeypatch.setenv("ORT_DISABLE_TELEMETRY", "0")
    monkeypatch.setattr("engmem.e5._verified", lambda *args: b"")
    monkeypatch.setattr(builtins, "__import__", observe)
    with pytest.raises(SemanticError, match="install"):
        Encoder(tmp_path)


def test_untrusted_files_rejected_before_runtime_import(tmp_path):
    (tmp_path / "tokenizer.json").write_bytes(b"{}")
    with pytest.raises(SemanticError, match="tokenizer.json checksum"):
        Encoder(tmp_path)
