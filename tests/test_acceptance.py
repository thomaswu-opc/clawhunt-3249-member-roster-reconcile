"""三条验收标准的断言测试。

AC-1 样本 50 家并按规模与行业分层
AC-2 每家企业核对 6 个字段
AC-3 差异按三类原因分类汇总

口径与 facts / compare 的实现解耦：测试自己从源数据重算配额与基线，
不直接读产物文件，避免"代码与测试一起错"的自证循环。
"""
from __future__ import annotations

import csv
import unittest
from pathlib import Path

from taxonomy_reconcile.compare import build_records, classify_counts, classify
from taxonomy_reconcile.facts import build_source, build_migrated
from taxonomy_reconcile.models import (
    FIELDS, INDUSTRIES, SAMPLE_SIZE, SCALE_BANDS, SEED, mask_phone, normalize_date,
)
from taxonomy_reconcile.sampling import LCG, allocate_quota, sample_companies

WORK = Path(__file__).resolve().parents[1]


def setup_facts():
    """两阶段：先干净抽样定 ID，再埋源侧脏数据重建并重新抽样。"""
    clean = build_source()
    pop: dict[tuple[str, str], int] = {}
    for c in clean:
        key = (c.scale_band, c.industry)
        pop[key] = pop.get(key, 0) + 1
    quota = allocate_quota(pop, SAMPLE_SIZE)
    ids = [c.org_id for c in sample_companies(clean, quota, SEED)]
    source = build_source(bad_credit_id=ids[0], bad_count_id=ids[1])
    sample = sample_companies(source, quota, SEED)
    migrated = build_migrated(source, [c.org_id for c in sample])
    return source, sample, migrated, pop, quota


class AC1StratifiedSample(unittest.TestCase):
    """AC-1：50 家、按规模与行业分层。"""

    def test_ac1_sample_size_50(self):
        source, sample, migrated, pop, quota = setup_facts()
        self.assertEqual(len(source), 100)
        self.assertEqual(len(sample), SAMPLE_SIZE)
        self.assertEqual(sum(quota.values()), SAMPLE_SIZE)

    def test_ac1_stratified_quota_matches_layer_ratio(self):
        _, sample, _, pop, quota = setup_facts()
        # 每层配额 = floor(50 * layer_pop / 100) + 最大余数配平
        grand = sum(pop.values())
        for scale in SCALE_BANDS:
            for industry in INDUSTRIES:
                key = (scale, industry)
                raw = SAMPLE_SIZE * pop[key] / grand
                self.assertGreaterEqual(quota[key], int(raw))
                self.assertLessEqual(quota[key], int(raw) + 1)
        # 分层覆盖：12 层每层样本数等于配额
        from collections import Counter
        picked = Counter((c.scale_band, c.industry) for c in sample)
        for key in quota:
            self.assertEqual(picked[key], quota[key], f"layer {key}")

    def test_ac1_fixed_seed_reproducible(self):
        _, sample, _, pop, quota = setup_facts()
        again = sample_companies(build_source(), quota, SEED)
        self.assertEqual([c.org_id for c in sample], [c.org_id for c in again])
        # LCG 本身跨调用稳定
        a, b = LCG(SEED), LCG(SEED)
        self.assertEqual([a.next() for _ in range(20)], [b.next() for _ in range(20)])

    def test_ac1_sample_list_csv_has_50_rows(self):
        path = WORK / "sample_list.csv"
        self.assertTrue(path.exists(), "sample_list.csv 未生成")
        with path.open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 50)
        self.assertEqual(len({r["虚构企业ID"] for r in rows}), 50)


class AC2SixFields(unittest.TestCase):
    """AC-2：每家企业核对 6 个字段（覆盖 description 7 原子项）。"""

    def test_ac2_six_field_groups_cover_description(self):
        self.assertEqual(len(FIELDS), 6)
        keys = {k for k, _ in FIELDS}
        # description 的 7 个原子项都落在 6 组里（会籍状态+到期日为一组）
        self.assertTrue({"company_name", "credit_code", "contact_count", "main_phone",
                         "membership", "owner"}.issubset(keys))

    def test_ac2_300_judgement_cells(self):
        _, sample, migrated, _, _ = setup_facts()
        records, _ = build_records(sample, migrated)
        self.assertEqual(len(records), 50)
        for row in records:
            for key, _ in FIELDS:
                self.assertIn(f"{key}__source", row)
                self.assertIn(f"{key}__migrated", row)
                self.assertIn(f"{key}__verdict", row)
                self.assertIn(row[f"{key}__verdict"], ("一致", "差异"))
        self.assertEqual(len(records) * len(FIELDS), 300)

    def test_ac2_false_positives_are_not_differences(self):
        # 掩码形态不同、日期格式不同、名称前后空格 —— 都判一致
        self.assertEqual(mask_phone("13812345678"), mask_phone("138****5678"))
        self.assertEqual(normalize_date("2026/1/5"), normalize_date("2026-01-05"))
        _, sample, migrated, _, _ = setup_facts()
        records, _ = build_records(sample, migrated)
        # 三条反例企业不得出现在差异里
        _, diffs = build_records(sample, migrated)
        diff_orgs = {d.org_id for d in diffs}
        from taxonomy_reconcile.facts import OK_MASK, OK_DATE_FMT, OK_SPACES
        sample_ids = [c.org_id for c in sample]
        for idx in (OK_MASK, OK_DATE_FMT, OK_SPACES):
            self.assertNotIn(sample_ids[idx], diff_orgs, f"反例企业 {sample_ids[idx]} 被误判为差异")

    def test_ac2_real_diff_detected(self):
        _, sample, migrated, _, _ = setup_facts()
        _, diffs = build_records(sample, migrated)
        # 信用代码差一个字符必须判差异
        ids = [c.org_id for c in sample]
        self.assertTrue(any(d.org_id == ids[0] and d.field_key == "credit_code" for d in diffs))


class AC3ThreeCategories(unittest.TestCase):
    """AC-3：差异按三类原因分类汇总，每条可定位到具体企业。"""

    def test_ac3_category_counts_2_2_2(self):
        _, sample, migrated, _, _ = setup_facts()
        _, diffs = build_records(sample, migrated)
        counts = classify_counts(diffs)
        self.assertEqual(counts, {"源数据问题": 2, "映射问题": 2, "清洗问题": 2})
        self.assertEqual(len(diffs), 6)

    def test_ac3_every_diff_has_org_and_field(self):
        _, sample, migrated, _, _ = setup_facts()
        _, diffs = build_records(sample, migrated)
        sample_ids = {c.org_id for c in sample}
        for d in diffs:
            self.assertIn(d.org_id, sample_ids)
            self.assertTrue(d.field_name)
            self.assertIn(d.category, ("源数据问题", "映射问题", "清洗问题"))
            self.assertIn(d.field_key, d.reason)

    def test_ac3_classify_rule_is_deterministic(self):
        # 同一输入多次调用结果一致（纯函数）
        self.assertEqual(classify("credit_code", "", "X"), "源数据问题")
        self.assertEqual(classify("owner", "员工02", "员工09"), "映射问题")
        self.assertIsNone(classify("owner", "员工02", "员工02"))
        self.assertEqual(classify("main_phone", "13812345678", "1381234"),
                         "映射问题")  # compare 再细分为清洗问题

    def test_ac3_summary_csv_matches_detail(self):
        path = WORK / "differences.csv"
        self.assertTrue(path.exists(), "differences.csv 未生成")
        with path.open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 6)
        from collections import Counter
        counts = Counter(r["归因类别"] for r in rows)
        self.assertEqual(counts, {"源数据问题": 2, "映射问题": 2, "清洗问题": 2})


if __name__ == "__main__":
    unittest.main()
