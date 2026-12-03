"""发布基线共用的样本统计。"""


def linear_percentile(values: list[float], fraction: float) -> float:
    """按线性插值计算分位数，样本为空时返回 0。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
