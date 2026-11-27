"""分层抽样：3 规模 × 4 行业，固定种子自写 LCG，层内按占比分配样本。"""
from __future__ import annotations

from .models import (
    INDUSTRIES, SAMPLE_SIZE, SCALE_BANDS, SEED, Company,
)


class LCG:
    """自写线性同余发生器，跨 Python 版本稳定（不依赖 random.Random 的实现）。

    参数取 Numerical Recipes 常用组：a=1664525, c=1013904223, m=2**32。
    """
    A = 1664525
    C = 1013904223
    M = 2 ** 32

    def __init__(self, seed: int):
        self.state = seed & 0xFFFFFFFF

    def next(self) -> int:
        self.state = (self.A * self.state + self.C) % self.M
        return self.state

    def below(self, n: int) -> int:
        if n <= 0:
            raise ValueError("n must be positive")
        return self.next() % n


def allocate_quota(population: dict[tuple[str, str], int], total: int = SAMPLE_SIZE) -> dict[tuple[str, str], int]:
    """按层内总体占比分配样本数，最大余数法配平到恰好 total。

    每层先取 floor(total * layer_pop / sum_pop)，余数按小数部分从大到小补齐，
    同余数按 (规模, 行业) 字典序 —— 保证结果与 Python 版本、字典顺序无关。
    """
    grand = sum(population.values())
    if grand <= 0:
        raise ValueError("empty population")

    quota: dict[tuple[str, str], int] = {}
    remainders: list[tuple[float, str, str]] = []
    for key in sorted(population):
        raw = total * population[key] / grand
        base = int(raw)
        quota[key] = base
        remainders.append((raw - base, key[0], key[1]))

    shortfall = total - sum(quota.values())
    remainders.sort(key=lambda r: (-r[0], r[1], r[2]))
    for _, scale, industry in remainders[:shortfall]:
        quota[(scale, industry)] += 1
    return quota


def sample_companies(
    companies: list[Company],
    quota: dict[tuple[str, str], int],
    seed: int = SEED,
) -> list[Company]:
    """在每层内用固定种子 LCG 抽样，返回按 (规模, 行业, 层内序号) 排序的样本。"""
    by_layer: dict[tuple[str, str], list[Company]] = {k: [] for k in quota}
    for c in companies:
        key = (c.scale_band, c.industry)
        if key in by_layer:
            by_layer[key].append(c)

    rng = LCG(seed)
    picked: list[Company] = []
    # 层顺序固定，避免字典遍历顺序影响随机序列
    for scale in SCALE_BANDS:
        for industry in INDUSTRIES:
            key = (scale, industry)
            pool = sorted(by_layer.get(key, []), key=lambda c: c.org_id)
            n = min(quota.get(key, 0), len(pool))
            if n == 0:
                continue
            indices = set()
            # Fisher-Yates 变体：从 [0, len-1] 反复抽不重复下标
            while len(indices) < n:
                idx = rng.below(len(pool))
                indices.add(idx)
            picked.extend(pool[i] for i in sorted(indices))
    return picked
