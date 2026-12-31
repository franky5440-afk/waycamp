"""報表頁接線：今天用即時數字、內容沒變不重寫。"""
import os
from datetime import datetime

from collector import history, main

M = "claude-opus-5-6"


def _entry(out):
    return {"by_model": {M: {"input_tokens": 0, "output_tokens": out, "cache_creation_input_tokens": 0,
                             "cache_creation_1h_input_tokens": 0, "cache_read_input_tokens": 0}},
            "projects": {"demo": out}}


def test_今天用即時數字而不是帳本舊值(tmp_path):
    today = datetime.now(main.TW).date().isoformat()
    history.record_day(tmp_path, today, _entry(1)["by_model"], {"demo": 1})
    assert main._sync_history(tmp_path, tmp_path / "none", today_entry=_entry(1_000_000)) == []
    page = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "$20.00" in page and "data:image/webp" in page
    assert history.load(tmp_path)["days"][today]["projects"] == {"demo": 1}, "不得回寫帳本"


def test_內容沒變就不重寫(tmp_path):
    main._sync_history(tmp_path, tmp_path / "none", today_entry=_entry(1_000_000))
    path = tmp_path / "report.html"
    os.utime(path, (1, 1))
    main._sync_history(tmp_path, tmp_path / "none", today_entry=_entry(1_000_000))
    assert path.stat().st_mtime == 1
    main._sync_history(tmp_path, tmp_path / "none", today_entry=_entry(2_000_000))
    assert path.stat().st_mtime > 1


def test_報表只有本人讀得到(tmp_path):
    path = tmp_path / "report.html"
    for _ in range(2):  # 第二輪內容沒變，也要把舊的 0644 收緊
        main._sync_history(tmp_path, tmp_path / "none", today_entry=_entry(1_000_000))
        assert path.stat().st_mode & 0o777 == 0o600
        path.chmod(0o644)


def test_憑證格式異常時錯誤訊息不帶出內容():
    import pytest
    from collector import usage_api
    with pytest.raises(RuntimeError) as e:
        usage_api.fetch("FAKE-SECRET\nX")
    assert "FAKE" not in str(e.value) and e.value.__suppress_context__
