"""近 7 天每日花費（handoff/PLAN-旅人營地-v1.md §1）。"""
from datetime import date, timedelta
from typing import Any, Dict, List

from collector import pricing

DAYS = 7


def series(days: Dict[str, Any], today_by_model: Dict[str, Any], today: date,
           table: Dict[str, Any]) -> List[Dict[str, Any]]:
    """固定 7 筆 {"date","usd"}，由舊到新。

    今天用即時掃描的用量：帳本要到跨日才會寫入當天。
    """
    out = []
    for back in range(DAYS - 1, -1, -1):
        key = (today - timedelta(days=back)).isoformat()
        by_model = today_by_model if back == 0 else (days.get(key) or {}).get("by_model")
        usd, _ = pricing.estimate_cost(by_model or {}, table)
        out.append({"date": key, "usd": round(usd, 2)})
    return out
