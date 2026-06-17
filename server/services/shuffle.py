"""
随机排序模块
使用基于种子的 Fisher-Yates 洗牌算法
"""
import hashlib
import random


def shuffle_with_seed(items: list, seed: str = "") -> list:
    """使用指定种子对列表进行随机排序"""
    if not items:
        return []

    result = list(items)

    if seed:
        seed_hash = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        rng = random.Random(seed_hash)
    else:
        rng = random.Random()

    for i in range(len(result) - 1, 0, -1):
        j = rng.randint(0, i)
        result[i], result[j] = result[j], result[i]

    return result
