"""所有測試共用的防護。"""
import importlib

import pytest


@pytest.fixture(autouse=True)
def _不得叫到真的_agy(monkeypatch):
    """測試會把家目錄換成假的；真的 agy 在那裡找不到登入狀態，會開瀏覽器要人登入。"""
    try:
        mod = importlib.import_module("collector.other_tools")
    except ImportError:
        return
    monkeypatch.setattr(mod, "AGY_PATHS", [])
