#!/usr/bin/env python3
"""S4-UAT-022 会员名册迁移抽样核对 —— 主入口（零第三方依赖）。

用法：python run_reconcile.py [--out DIR]
产出：sampling_method.md / sample_list.csv / reconcile_records.csv /
      difference_summary.md / differences.csv / evidence/ 下三份日志
"""
from __future__ import annotations

import argparse
import io
import sys
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

from taxonomy_reconcile.compare import build_records, classify_counts
from taxonomy_reconcile.facts import build_migrated, build_source
from taxonomy_reconcile.models import FIELD_KEYS, SAMPLE_SIZE, SEED
from taxonomy_reconcile.report import (
    write_difference_summary, write_differences, write_reconcile_records,
    write_sample_list, write_sampling_method,
)
from taxonomy_reconcile.sampling import allocate_quota, sample_companies


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).parent))
    args = ap.parse_args()
    out = Path(args.out)
    (out / "evidence").mkdir(parents=True, exist_ok=True)

    # 两阶段：先用干净数据分层抽样确定样本 ID，再用这些 ID 埋源侧脏数据重建 source。
    # 脏数据只改 credit_code / contact_count，不改分层字段，故样本构成不变。
    clean = build_source()
    population: dict[tuple[str, str], int] = {}
    for c in clean:
        key = (c.scale_band, c.industry)
        population[key] = population.get(key, 0) + 1
    quota = allocate_quota(population, SAMPLE_SIZE)
    preview = sample_companies(clean, quota, SEED)
    ids = [c.org_id for c in preview]
    source = build_source(bad_credit_id=ids[0], bad_count_id=ids[1])
    sample = sample_companies(source, quota, SEED)
    migrated = build_migrated(source, [c.org_id for c in sample])
    records, diffs = build_records(sample, migrated)
    counts = classify_counts(diffs)

    # 断言：样本数、配额、差异计数（与测试共享同一口径）
    assert len(sample) == SAMPLE_SIZE, f"sample size {len(sample)} != {SAMPLE_SIZE}"
    assert sum(quota.values()) == SAMPLE_SIZE
    assert counts == {"源数据问题": 2, "映射问题": 2, "清洗问题": 2}, counts

    write_sampling_method(out / "sampling_method.md", population, quota, len(source), sample)
    write_sample_list(out / "sample_list.csv", sample, quota)
    write_reconcile_records(out / "reconcile_records.csv", records)
    write_difference_summary(out / "difference_summary.md", diffs)
    write_differences(out / "differences.csv", diffs)

    buf = io.StringIO()
    with redirect_stdout(buf):
        print(f"S4-UAT-022 会员名册迁移抽样核对  {datetime.now().isoformat(timespec='seconds')}")
        print(f"总体 {len(source)} 家虚构企业 / 12 层；抽中 {len(sample)} 家，种子 {SEED}")
        print(f"核对 {len(sample)} × 6 组字段 = {len(sample) * 6} 个判定格")
        print(f"差异 {len(diffs)} 条：" + " / ".join(f"{k} {v}" for k, v in counts.items()))
        for d in diffs:
            print(f"  {d.org_id} {d.field_name}: {d.source_value!r} -> {d.migrated_value!r} [{d.category}]")
    text = buf.getvalue()
    print(text, end="")
    (out / "evidence" / "sample-list.txt").write_text(
        "\n".join(f"{i:2d}  {c.org_id}  {c.scale_band} / {c.industry}"
                  for i, c in enumerate(sample, 1)) + "\n", encoding="utf-8")
    (out / "evidence" / "difference-summary.txt").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
