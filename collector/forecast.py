"""額度用完預估（handoff/PLAN-旅人營地-v1.md §1）。"""
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List

SESSION_WINDOW = timedelta(hours=5)
WEEKLY_WINDOW = timedelta(days=7)
# 窗口剛開始時用量太少，平均速度沒有代表性
MIN_ELAPSED_PERCENT = 5


def _window(kind: Any):
    if kind == "session":
        return SESSION_WINDOW
    if isinstance(kind, str) and kind.startswith("weekly_"):
        return WEEKLY_WINDOW
    return None


def _result(status: str, percent_at_reset=None, early_minutes=None) -> Dict[str, Any]:
    return {"status": status, "percent_at_reset": percent_at_reset,
            "early_minutes": early_minutes}


def _annotate_one(limit: Dict[str, Any], now: datetime, stale: bool) -> Dict[str, Any]:
    out = dict(limit, elapsed_percent=None, forecast=_result("unknown"))
    window = (timedelta(minutes=limit["window_minutes"]) if limit.get("window_minutes")
              else _window(limit.get("kind")))
    if window is None:
        return out
    try:
        resets_at = datetime.fromisoformat(limit.get("resets_at").replace("Z", "+00:00"))
        remaining = resets_at - now
    except (AttributeError, ValueError, TypeError):
        return out
    # 已過重置時間，或離重置比整個窗口還久：兩種都推不出窗口過了多少
    if not timedelta(0) < remaining <= window:
        return out

    elapsed = window - remaining
    elapsed_percent = elapsed / window * 100
    out["elapsed_percent"] = round(elapsed_percent, 1)

    used = limit.get("percent")
    if (stale or elapsed_percent < MIN_ELAPSED_PERCENT
            or isinstance(used, bool) or not isinstance(used, (int, float))
            or not math.isfinite(used)):
        return out

    if used >= 100:
        out["forecast"] = _result("early", early_minutes=round(remaining.total_seconds() / 60))
        return out

    projected = used / (elapsed / window)
    if projected > 100:
        to_full = elapsed.total_seconds() * (100 - used) / used
        early = round((remaining.total_seconds() - to_full) / 60)
        # 不到一分鐘的「提早」多半是浮點誤差，當成剛好用滿
        if early >= 1:
            out["forecast"] = _result("early", early_minutes=early)
            return out
        projected = 100
    out["forecast"] = _result("ok", percent_at_reset=round(projected, 1))
    return out


def annotate(limits: List[Dict[str, Any]], now: datetime,
             stale: bool = False) -> List[Dict[str, Any]]:
    """替每筆額度加上 elapsed_percent 與 forecast，回傳新的 list。"""
    return [_annotate_one(limit, now, stale) for limit in limits]
