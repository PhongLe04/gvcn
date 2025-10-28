from datetime import datetime
from typing import Dict, Iterable, List, Optional


def parse_date(date_str: str) -> Optional[str]:
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date().isoformat()
    except Exception:
        return None


def compute_final_score(score_row: Dict[str, Optional[float]]) -> Optional[float]:
    weights = {
        "dgtx1_hk1": 0.5,
        "dgtx2_hk1": 0.5,
        "dgtx3_hk1": 0.5,
        "dggk_hk1": 1.5,
        "dgck_hk1": 2.5,
        "dgtx1_hk2": 0.5,
        "dgtx2_hk2": 0.5,
        "dgtx3_hk2": 0.5,
        "dggk_hk2": 1.5,
        "dgck_hk2": 2.5,
    }
    total_weight = sum(weights.values())
    score_sum = 0.0
    for field, weight in weights.items():
        value = score_row.get(field)
        if value is None:
            return None
        score_sum += value * weight
    return round(score_sum / total_weight, 2)


def to_select_options(items: Iterable[str]) -> List[str]:
    return sorted(set(items))
