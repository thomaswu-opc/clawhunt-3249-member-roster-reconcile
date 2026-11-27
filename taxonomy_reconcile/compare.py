"""逐字段比对与三类差异归因（纯函数，不依赖存储）。

三类归因规则：
  源数据问题 —— 源侧空值 / 非法值（如负数），迁移侧无法凭空修好，须回溯源系统；
  映射问题   —— 两侧都有值且归一化后仍不同，说明枚举/外键映射配置错；
  清洗问题   —— 源侧有值，迁移侧被截断 / 错误改写，说明清洗规则有 bug。
"""
from __future__ import annotations

from typing import Any

from .models import (
    Company, DiffRecord, FIELD_KEYS, FIELDS, SOURCE_CATEGORIES,
    mask_phone, normalize_date,
)


def _source_is_bad(src: Any, field_key: str) -> bool:
    """源侧是否本身有问题（空值 / 非法值）。"""
    if src is None or (isinstance(src, str) and not src.strip()):
        return True
    if field_key == "contact_count":
        try:
            return int(src) < 0
        except (TypeError, ValueError):
            return True
    return False


def _normalized(field_key: str, value: Any) -> Any:
    """按字段口径归一化，用于消除"看似差异应判一致"的反例。"""
    if field_key == "main_phone":
        return mask_phone(str(value))
    if field_key == "membership":
        # membership 的记录值在 compare_company 里展开为 "status|expiry"
        parts = str(value).split("|", 1)
        if len(parts) == 2:
            return f"{parts[0].strip()}|{normalize_date(parts[1])}"
        return str(value).strip()
    if isinstance(value, str):
        return value.strip()
    return value


def classify(field_key: str, source_value: Any, migrated_value: Any) -> str | None:
    """返回差异类别；若两侧按口径一致则返回 None。

    判定顺序固定：先看源侧是否坏（源数据问题），再看归一化后是否仍不同
    （映射问题），否则若原始字面不同则是清洗归一化造成 —— 已归一化的差异
    不会走到这一步，所以这里只可能是迁移侧被错误改写（清洗问题）。
    """
    if _source_is_bad(source_value, field_key):
        return "源数据问题"
    if _normalized(field_key, source_value) != _normalized(field_key, migrated_value):
        return "映射问题"
    return None


def _field_value(company: Company | None, migrated: dict, field_key: str) -> Any:
    if company is None:
        return migrated.get(field_key, "")
    if field_key == "company_name":
        return company.company_name
    if field_key == "credit_code":
        return company.credit_code
    if field_key == "contact_count":
        return company.contact_count
    if field_key == "main_phone":
        return company.main_phone
    if field_key == "membership":
        return f"{company.membership_status}|{company.expiry_date}"
    if field_key == "owner":
        return company.owner
    raise KeyError(field_key)


def compare_company(
    source: Company, migrated: dict, field_key: str, field_name: str
) -> tuple[bool, str, str, str | None]:
    """返回 (是否一致, 源值展示, 迁移值展示, 差异类别或 None)。

    清洗问题单列：源侧正常、迁移侧值被截断或错误规范化 ——
    由 classify 判为映射问题后，再按下述条件细分为清洗问题：
    迁移值是源值的真前缀，或日期被改成另一天（源日期合法、目标日期合法但不同）。
    """
    src = _field_value(source, None, field_key)
    dst = _field_value(None, migrated, field_key)
    category = classify(field_key, src, dst)
    if category is None:
        return True, str(src), str(dst), None

    if category == "映射问题":
        # 迁移值是源值的真前缀 -> 清洗截断
        s_txt, d_txt = str(src), str(dst)
        if d_txt and len(d_txt) < len(s_txt) and s_txt.startswith(d_txt):
            category = "清洗问题"
        elif field_key == "membership":
            # 会籍状态/到期日：状态英文大写、日期归到月初 -> 清洗规则错误
            s_status, s_date = s_txt.split("|", 1)
            d_status, d_date = str(dst).split("|", 1)
            if s_status == d_status and normalize_date(s_date) != normalize_date(d_date):
                category = "清洗问题"

    return False, str(src), str(dst), category


def build_records(
    source: list[Company], migrated: dict[str, dict]
) -> tuple[list[dict], list[DiffRecord]]:
    """对每家企业的 6 组字段逐项比对，返回 (核对记录行, 差异明细)。"""
    records: list[dict] = []
    diffs: list[DiffRecord] = []
    for c in source:
        row: dict[str, Any] = {"org_id": c.org_id, "scale_band": c.scale_band, "industry": c.industry}
        for key, name in FIELDS:
            ok, s, d, cat = compare_company(c, migrated[c.org_id], key, name)
            row[f"{key}__source"] = s
            row[f"{key}__migrated"] = d
            row[f"{key}__verdict"] = "一致" if ok else "差异"
            if not ok:
                diffs.append(DiffRecord(
                    org_id=c.org_id, field_key=key, field_name=name,
                    source_value=s, migrated_value=d,
                    reason=_reason_for(key, cat), category=cat or "未分类",
                ))
        records.append(row)
    return records, diffs


def _reason_for(field_key: str, category: str | None) -> str:
    base = {
        "源数据问题": "源侧空值或非法值，需回溯源系统补录",
        "映射问题": "两侧均有值且归一化后仍不同，需检查枚举/外键映射",
        "清洗问题": "迁移侧值被截断或错误规范化，需检查清洗规则",
    }.get(category or "", "待人工复核")
    return f"{base}（字段：{field_key}）"


def classify_counts(diffs: list[DiffRecord]) -> dict[str, int]:
    """三类差异计数（含 0 值项，便于对照埋点期望）。"""
    counts = {k: 0 for k in SOURCE_CATEGORIES}
    for d in diffs:
        if d.category in counts:
            counts[d.category] += 1
    return counts
