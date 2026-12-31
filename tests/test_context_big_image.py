"""對話裡讀了大圖時，圖的內容會塞滿檔尾，用量要往前多找，不能整個人消失或拿到開頭的舊數字。"""
import json

from collector import session_context as sc


def _usage(tokens, **extra):
    return json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": tokens}}, **extra}) + "\n"


def _image(size):
    return json.dumps({"type": "user", "message": {"content": "A" * size}}) + "\n"


def _tokens(path):
    usage = sc._scan_session_file(path)[0]
    return usage and usage["input_tokens"]


def test_檔尾被大圖塞滿時往前找最後一則(tmp_path):
    f = tmp_path / "a.jsonl"
    f.write_text(_usage(1) + _image(sc.HEAD_BYTES) + _usage(500) + _usage(777) + _usage(9, isSidechain=True)
                 + _image(1_300_000) * 3, encoding="utf-8")
    assert _tokens(f) == 777


def test_開頭的舊數字不得當成現在的(tmp_path):
    f = tmp_path / "a.jsonl"
    f.write_text(_usage(1) + _image(2_000_000) + _usage(777) + _image(400_000), encoding="utf-8")
    assert _tokens(f) == 777


def test_檔尾本來就有時不多讀(tmp_path, monkeypatch):
    f = tmp_path / "a.jsonl"
    f.write_text(_image(2_000_000) + _usage(777), encoding="utf-8")
    monkeypatch.setattr(sc, "_find_usage_backwards", lambda *a: 1 / 0)
    assert _tokens(f) == 777


def test_往前找有上限(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "MAX_TAIL_BYTES", 1_000_000)
    f = tmp_path / "a.jsonl"
    f.write_text(_image(600_000) + _usage(777) + _image(3_000_000), encoding="utf-8")
    assert _tokens(f) is None
