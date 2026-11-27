"""虚构迁移事实生成器（精确 100 家 + 6 条差异埋点）。

埋点不写死企业 ID —— 由调用方传入抽中的样本 ID 列表，取样本中固定位次的
企业承载埋点。这样无论分层抽样结果如何，6 条差异（2/2/2）与 3 条反例
都落在被抽中的样本内，差异计数与方案承诺一致且可复现。

所有企业名、代码、手机号均为虚构，不含真实个人信息或企业信息。
"""
from __future__ import annotations

from .models import Company, INDUSTRIES, SCALE_BANDS

INDUSTRY_PREFIX = {"制造": "精工", "服务": "汇泽", "科技": "云启", "其他": "恒信"}
SUFFIX = ["一厂", "二厂", "三厂", "四厂", "五厂", "六厂", "七厂", "八厂", "九厂", "十厂"]

# 埋点位次（在抽中样本中的位置索引）—— 2/2/2 真实差异 + 3 条反例
SOURCE_BAD_CREDIT = 0   # 源数据问题：源侧信用代码缺失
SOURCE_BAD_COUNT = 1    # 源数据问题：源侧联系人数为负
MAP_STATUS = 2          # 映射问题：会籍状态枚举映射错
MAP_OWNER = 3           # 映射问题：负责员工映射错
CLEAN_PHONE = 4         # 清洗问题：手机号被截断
CLEAN_DATE = 5          # 清洗问题：到期日被错误改写
OK_MASK = 6             # 反例：仅掩码形态不同
OK_DATE_FMT = 7         # 反例：日期格式不同但同一天
OK_SPACES = 8           # 反例：名称前后空格


def build_source(bad_credit_id: str = "", bad_count_id: str = "") -> list[Company]:
    """构造恰好 100 家虚构企业；两家带源侧脏数据（ID 由抽样结果决定后传入）。"""
    out: list[Company] = []
    n = 0
    for si, scale in enumerate(SCALE_BANDS):
        for ii, industry in enumerate(INDUSTRIES):
            layer_size = 6 + (si * 4 + ii * 3) % 7
            for j in range(layer_size):
                n += 1
                if len(out) >= 100:
                    break
                oid = f"F{n:03d}"
                out.append(Company(
                    org_id=oid,
                    company_name=f"{INDUSTRY_PREFIX[industry]}{SUFFIX[j % len(SUFFIX)]}{j // len(SUFFIX) + 1}号有限责任公司",
                    credit_code="" if oid == bad_credit_id else f"91{j:02d}{ii:02d}{si:02d}{n:04d}X",
                    contact_count=-1 if oid == bad_count_id else 1 + (j % 4),
                    main_phone=f"138{n:04d}{j:04d}",
                    membership_status=["有效", "停用"][j % 5 == 0],
                    expiry_date=f"2026-{(j % 12) + 1:02d}-{(j % 27) + 1:02d}",
                    owner=f"员工{(j % 6) + 1:02d}",
                    scale_band=scale, industry=industry,
                ))
            if len(out) >= 100:
                break
        if len(out) >= 100:
            break
    return out


def _replace(c: Company, **changes) -> Company:
    vals = c.__dict__.copy()
    vals.update(changes)
    return Company(**vals)


def build_migrated(source: list[Company], sample_ids: list[str]) -> dict[str, dict]:
    """由源数据生成迁移后记录；差异埋点落在 sample_ids 指定企业上。"""
    migrated: dict[str, dict[str, object]] = {}
    for c in source:
        migrated[c.org_id] = {
            "company_name": c.company_name,
            "credit_code": c.credit_code,
            "contact_count": c.contact_count,
            "main_phone": c.main_phone,
            "membership": f"{c.membership_status}|{c.expiry_date}",
            "owner": c.owner,
        }
    if len(sample_ids) < 9:
        raise ValueError("need at least 9 sampled companies for embedded cases")

    def at(i: int) -> str:
        return sample_ids[i]

    # 源数据问题 2 条：源侧本身脏（由 build_source 的 bad_*_id 埋入），迁移侧被清理为合法值
    migrated[at(SOURCE_BAD_CREDIT)]["credit_code"] = "91440300MISSINGX"
    migrated[at(SOURCE_BAD_COUNT)]["contact_count"] = 0

    # 映射问题 2 条：两侧都有值，归一化后仍不同
    _s, _d = str(migrated[at(MAP_STATUS)]["membership"]).split("|", 1)
    migrated[at(MAP_STATUS)]["membership"] = f"EXPIRED|{_d}"
    migrated[at(MAP_OWNER)]["owner"] = "员工09"

    # 清洗问题 2 条：源侧正常，迁移侧被截断/错误改写
    migrated[at(CLEAN_PHONE)]["main_phone"] = str(migrated[at(CLEAN_PHONE)]["main_phone"])[:7]
    _s, _d = str(migrated[at(CLEAN_DATE)]["membership"]).split("|", 1)
    migrated[at(CLEAN_DATE)]["membership"] = f"{_s}|2026-01-01"

    # 反例 3 条：按口径应判一致
    p = str(migrated[at(OK_MASK)]["main_phone"])
    migrated[at(OK_MASK)]["main_phone"] = p[:3] + "****" + p[-4:]
    _s, _d = str(migrated[at(OK_DATE_FMT)]["membership"]).split("|", 1)
    # 基于源数据的真实日期只改格式：2026-01-05 -> 2026/1/5（同一天）
    y, m, d = _d.split("-")
    migrated[at(OK_DATE_FMT)]["membership"] = f"{_s}|{int(y)}/{int(m)}/{int(d)}"
    migrated[at(OK_SPACES)]["company_name"] = "  " + str(migrated[at(OK_SPACES)]["company_name"]) + "  "

    return migrated  # type: ignore[return-value]
