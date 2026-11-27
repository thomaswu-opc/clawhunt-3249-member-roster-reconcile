"""产物写出：抽样方法说明、抽样清单、核对记录、差异分类汇总、差异明细。"""
from __future__ import annotations

import csv
from pathlib import Path

from .compare import classify_counts
from .models import (
    FIELDS, INDUSTRIES, SAMPLE_SIZE, SCALE_BANDS, SEED, SOURCE_CATEGORIES,
    Company, DiffRecord,
)


def write_sample_list(path: Path, sample: list[Company], quota: dict) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["序号", "虚构企业ID", "规模层", "行业层", "层内配额", "抽样标志"])
        for i, c in enumerate(sample, 1):
            w.writerow([
                i, c.org_id, c.scale_band, c.industry,
                quota[(c.scale_band, c.industry)], "抽中",
            ])


def write_reconcile_records(path: Path, rows: list[dict]) -> None:
    header = ["虚构企业ID", "规模层", "行业层"]
    for key, name in FIELDS:
        header += [f"{name}·源值", f"{name}·迁移值", f"{name}·判定"]
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        for row in rows:
            line = [row["org_id"], row["scale_band"], row["industry"]]
            for key, _ in FIELDS:
                line += [row[f"{key}__source"], row[f"{key}__migrated"], row[f"{key}__verdict"]]
            w.writerow(line)


def write_differences(path: Path, diffs: list[DiffRecord]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["虚构企业ID", "字段组", "字段键", "源值", "迁移值", "归因类别", "判定依据"])
        for d in diffs:
            w.writerow([d.org_id, d.field_name, d.field_key, d.source_value,
                        d.migrated_value, d.category, d.reason])


def write_sampling_method(
    path: Path, population: dict, quota: dict, source_count: int, sample: list[Company]
) -> None:
    lines = [
        "# 抽样方法说明（S4-UAT-022 会员名册迁移核对）",
        "",
        "## 1. 分层框",
        "",
        f"总体 {source_count} 家虚构企业，按 **3 规模层 × 4 行业层 = 12 层**分层。",
        "规模层：" + " / ".join(SCALE_BANDS) + "；行业层：" + " / ".join(INDUSTRIES) + "。",
        "",
        "| 规模层 | 行业层 | 总体家数 | 抽样配额 | 抽样比例 |",
        "|---|---|---:|---:|---:|",
    ]
    for scale in SCALE_BANDS:
        for industry in INDUSTRIES:
            key = (scale, industry)
            pop = population.get(key, 0)
            q = quota.get(key, 0)
            ratio = f"{q / pop * 100:.1f}%" if pop else "—"
            lines.append(f"| {scale} | {industry} | {pop} | {q} | {ratio} |")
    lines += [
        f"| **合计** | | **{sum(population.values())}** | **{sum(quota.values())}** | |",
        "",
        "## 2. 配额算法",
        "",
        f"按层内总体占比分配，目标样本数 **{SAMPLE_SIZE}**。每层先取 "
        "`floor(total × layer_pop / grand_pop)`，剩余名额按小数部分从大到小补齐，"
        "同余数按 `(规模, 行业)` 字典序 —— 结果与 Python 版本、字典遍历顺序无关。",
        "",
        "## 3. 层内随机",
        "",
        f"固定种子 **{SEED}** 的自写 LCG（`a=1664525, c=1013904223, m=2^32`），"
        "不依赖 `random.Random`（其内部实现跨 Python 版本可能变化）。"
        "层顺序固定为规模层 × 行业层字典序，层内企业按虚构 ID 排序后抽样，"
        "复跑两次得到完全一致的 50 家清单。",
        "",
        "## 4. 样本清单",
        "",
        f"实际抽中 **{len(sample)}** 家，逐行见 `sample_list.csv`"
        "（列：序号 / 虚构企业 ID / 规模层 / 行业层 / 层内配额 / 抽样标志）。",
        "",
        "## 5. 核对字段口径（6 组，覆盖 description 全部原子项）",
        "",
        "description 原文列出 7 个原子项，其中「会籍状态与到期日」为并列的一项，"
        "按 AC-2「6 个字段」归为 1 组复合字段（内部比对状态与日期两个子项），"
        "因此 6 组完整覆盖原文全部原子项，不遗漏「负责员工」。",
        "",
    ]
    for i, (key, name) in enumerate(FIELDS, 1):
        lines.append(f"{i}. **{name}**（`{key}`）")
    lines += [
        "",
        "- 手机号：两侧统一 `mask_phone()` 脱敏后比对（前 3 后 4，中间掩码），"
        "掩码形态不同不算差异。",
        "- 到期日：两侧统一 `normalize_date()` 归一（`YYYY/M/D` 与 `YYYY-MM-DD` 视为同一天）。",
        "- 文本：两侧 `strip()` 后比对，前后空格不算差异。",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_difference_summary(path: Path, diffs: list[DiffRecord]) -> None:
    counts = classify_counts(diffs)
    lines = [
        "# 差异分类汇总（S4-UAT-022）",
        "",
        "按 description 指定的三类原因归因，每条差异都带虚构企业 ID + 字段组 + 判定依据，"
        "可回查到具体记录行。",
        "",
        "## 分类计数",
        "",
        "| 类别 | 条数 |",
        "|---|---:|",
    ]
    for cat in SOURCE_CATEGORIES:
        lines.append(f"| {cat} | {counts[cat]} |")
    lines += [f"| **总计** | **{len(diffs)}** |", "", "## 判定规则", "",
              "- **源数据问题**：源侧空值 / 非法值（如负的联系人数），迁移侧无法凭空修好，须回溯源系统；",
              "- **映射问题**：两侧都有值且归一化后仍不同，说明枚举 / 外键映射配置错；",
              "- **清洗问题**：源侧正常，迁移侧被截断或错误规范化，说明清洗规则有 bug。",
              "", "## 明细（按类别分组）", ""]
    for cat in SOURCE_CATEGORIES:
        lines += [f"### {cat}（{counts[cat]} 条）", ""]
        rows = [d for d in diffs if d.category == cat]
        if not rows:
            lines += ["（无）", ""]
            continue
        lines += ["| 虚构企业 ID | 字段组 | 源值 | 迁移值 | 判定依据 |",
                  "|---|---|---|---|---|"]
        for d in rows:
            lines.append(f"| {d.org_id} | {d.field_name} | `{d.source_value}` | "
                         f"`{d.migrated_value}` | {d.reason} |")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
