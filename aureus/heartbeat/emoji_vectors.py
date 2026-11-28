"""表情图片及文本向量检索共用的归一化约束。"""

from math import hypot, isfinite


def normalized(vector: tuple[float, ...]) -> tuple[float, ...]:
    """返回单位向量；零向量及非有限值不可比较。"""
    norm = hypot(*vector)
    if not isfinite(norm) or norm < 1e-12:
        return ()
    return tuple(value / norm for value in vector)
