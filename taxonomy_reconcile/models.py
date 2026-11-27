"""数据模型与口径常量。

6 组字段口径（对齐 AC-2「每家企业核对 6 个字段」与 description 原文）：
  description 列了 7 个原子项，其中「会籍状态与到期日」在原文中是一个并列项，
  按 6 组核对时把它归为一组复合字段（内部比对两个子项），既满足 AC 的 6 组，
  又覆盖 description 的全部 7 个原子项 —— 不漏「负责员工」。
"""
from __future__ import annotations

from dataclasses import dataclass

# 6 组核对字段：键 = CSV 列名前缀，值 = 中文名
FIELDS = [
    ("company_name", "企业名称"),
    ("credit_code", "统一社会信用代码"),
    ("contact_count", "联系人数量"),
    ("main_phone", "主联系人手机号（脱敏比对）"),
    ("membership", "会籍状态与到期日"),
    ("owner", "负责员工"),
]
FIELD_KEYS = [k for k, _ in FIELDS]

# 分层维度：3 规模 × 4 行业 = 12 层
SCALE_BANDS = ["微型(<20)", "小型(20-99)", "中型(100+)"]
INDUSTRIES = ["制造", "服务", "科技", "其他"]
SAMPLE_SIZE = 50
SEED = 20261130

SOURCE_CATEGORIES = ["源数据问题", "映射问题", "清洗问题"]


@dataclass(frozen=True)
class Company:
    """虚构会员企业。org_id 为虚构编号，不含任何真实企业或个人身份信息。"""
    org_id: str
    company_name: str
    credit_code: str
    contact_count: int
    main_phone: str
    membership_status: str
    expiry_date: str
    owner: str
    scale_band: str
    industry: str


@dataclass(frozen=True)
class DiffRecord:
    org_id: str
    field_key: str
    field_name: str
    source_value: str
    migrated_value: str
    reason: str
    category: str


def mask_phone(phone: str) -> str:
    """脱敏：保留前 3 后 4，中间掩码。对已掩码值幂等（两侧同一函数）。"""
    s = str(phone).strip()
    digits = "".join(c for c in s if c.isdigit())
    if len(digits) < 7:
        return digits
    # 已掩码形态（含 *）时保持掩码宽度，只规整数字部分
    stars = max(0, len(s) - 7) if "*" in s else len(digits) - 7
    return digits[:3] + "*" * stars + digits[-4:]


def normalize_date(value: str) -> str:
    """日期归一：YYYY/M/D 与 YYYY-MM-DD 视为同一天，避免格式差异误报。"""
    parts = value.replace("/", "-").split("-")
    if len(parts) != 3:
        return value.strip()
    try:
        return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    except ValueError:
        return value.strip()
