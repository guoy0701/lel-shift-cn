#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可燃气体探测器 LEL 新旧口径换算 + 台账体检。

纯标准库实现，兼容 Python 3.8+。
对照两套爆炸下限口径：
  - GB 15322.1-2019 表4
  - GB 15322.1-2026 表7（新标，实施日 2027-08-01）
"""
import argparse
import csv
import json
import os
import sys
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# 基础数据
# ---------------------------------------------------------------------------

LEL_2019 = {
    "甲烷": 5.0,
    "丙烷": 2.2,
    "丁烷": 1.8,
    "戊烷": 1.7,
    "庚烷": 1.1,
    "苯乙烯": 1.1,
    "乙炔": 2.3,
    "甲苯": 1.2,
    "二甲苯": 1.0,
    "丙酮": 2.5,
    "甲醇": 5.5,
    "乙醇": 3.3,
    "乙酸": 4.0,
    "乙酸乙酯": 2.0,
    "氢气": 4.0,
}

LEL_2026 = {
    "甲烷": 4.4,
    "丙烷": 1.7,
    "丁烷": 1.4,
    "戊烷": 1.1,
    "庚烷": 0.8,
    "苯乙烯": 1.1,
    "乙炔": 2.3,
    "甲醇": 6.0,
    "氢气": 4.0,
    "乙醇": 3.1,
    "乙酸": 4.0,
    "乙酸乙酯": 2.0,
}

NEW_DATE = "2027-08-01"

# 别名 -> (标准名, 提示串)
_ALIASES = {
    "天然气": ("甲烷", ""),
    "CH4": ("甲烷", ""),
    "NG": ("甲烷", ""),
    "液化石油气": ("丙烷", "液化石油气是丙烷丁烷混合气，按丙烷口径算，实际以说明书的标定气为准"),
    "液化气": ("丙烷", "液化石油气是丙烷丁烷混合气，按丙烷口径算，实际以说明书的标定气为准"),
    "LPG": ("丙烷", "液化石油气是丙烷丁烷混合气，按丙烷口径算，实际以说明书的标定气为准"),
    "C3H8": ("丙烷", "液化石油气是丙烷丁烷混合气，按丙烷口径算，实际以说明书的标定气为准"),
    "C4H10": ("丁烷", ""),
    "异丁烷": ("丁烷", ""),
    "正丁烷": ("丁烷", ""),
    "正戊烷": ("戊烷", ""),
    "C5H12": ("戊烷", ""),
    "正庚烷": ("庚烷", ""),
    "C7H16": ("庚烷", ""),
    "H2": ("氢气", ""),
    "CO": ("一氧化碳", ""),
}

CSV_FIELDS = [
    "位号", "区域", "场所类型", "目标气体", "执行标准", "制造日期", "LEL口径",
    "低限设定值%LEL", "高限设定值%LEL", "投用日期", "传感器使用期限年",
    "上次检验日期", "标定气浓度%vol", "标定期望读数%LEL",
]


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _s(v):
    """单元格取值转字符串（None -> ""），去首尾空白。"""
    if v is None:
        return ""
    return str(v).strip()


def _float(v):
    """转 float，失败返回 None。"""
    s = _s(v)
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_date(s):
    """解析 YYYY-MM-DD（容忍带 / 或多余字符前缀），失败返回 None。"""
    s = _s(s)
    if not s:
        return None
    cand = s.replace("/", "-")[:10]
    try:
        y, m, d = cand.split("-")
        y, m, d = int(y), int(m), int(d)
        date(y, m, d)
        return date(y, m, d)
    except (ValueError, TypeError):
        return None


def _fmt_date(dt):
    return dt.strftime("%Y-%m-%d") if dt else ""


def _add_years(d, years):
    """整年加；2月29日退到2月28日。"""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(month=2, day=28, year=d.year + years)


def _add_months(d, months):
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    while True:
        try:
            return date(y, m, d.day)
        except ValueError:
            if d.day > 28:
                d = d.replace(day=28)
            else:
                raise


def _basis_table(basis):
    """口径字符串前 4 个字符取年份，返回对应表；未知按 2019。"""
    y = (_s(basis)[:4])
    if y == "2026":
        return LEL_2026
    return LEL_2019


# ---------------------------------------------------------------------------
# 换算函数（测试直接调用）
# ---------------------------------------------------------------------------

def norm_gas(name):
    """标准化气体名，返回 (标准名, 提示串)。去空格、不分大小写。"""
    key = "".join(_s(name).split()).upper()
    hit = _ALIASES.get(key)
    if hit:
        return hit
    return (_s(name), "")


def to_vol(gas, pct_lel, basis):
    """%LEL 设定值 -> %vol。表里没有返回 None。"""
    name, _ = norm_gas(gas)
    tbl = _basis_table(basis)
    if name not in tbl:
        return None
    return float(pct_lel) / 100.0 * tbl[name]


def to_lel(gas, vol, basis):
    """%vol 浓度 -> %LEL。表里没有返回 None。"""
    name, _ = norm_gas(gas)
    tbl = _basis_table(basis)
    if name not in tbl:
        return None
    return float(vol) / tbl[name] * 100.0


def shift(gas, pct, frm, to):
    """同一报警点从 frm 口径换算到 to 口径后的 %LEL。任一表没有返回 None。"""
    name, _ = norm_gas(gas)
    t1, t2 = _basis_table(frm), _basis_table(to)
    if name not in t1 or name not in t2:
        return None
    return float(pct) * t1[name] / t2[name]


def setpoint_ok(kind, low, high):
    """2026 版报警设定值范围检查。high 可为 None（不检查高限）。"""
    kind = _s(kind)
    ok = True
    if kind in ("工业", "管井"):
        ok = ok and (low is not None and 10 <= low <= 60)
        if high is not None:
            ok = ok and (10 <= high <= 60)
    elif kind == "商业":
        ok = ok and (low is not None and 5 <= low <= 25)
        if high is not None:
            ok = ok and (30 <= high <= 50)
    elif kind == "工业及商业":
        ok = ok and (low is not None and 10 <= low <= 25)
        if high is not None:
            ok = ok and (30 <= high <= 50)
    elif kind == "家用":
        ok = ok and (low is not None and 5 <= low <= 25)
    # 其他 kind 不检查
    return ok


# ---------------------------------------------------------------------------
# 台账体检
# ---------------------------------------------------------------------------

_MIX_MSG_FMT = "同一区域同一气体新旧口径混用：同样浓度两种表读数差 {n}%"


def check_rows(rows, today):
    """逐行体检。返回 dict 列表（与输入行一一对应）。"""
    today_d = _parse_date(today)
    results = []
    for row in rows:
        results.append(_check_one(row, today_d))

    # 混用检查：所有行处理完后按（区域, 标准气体名）分组
    groups = {}
    for res in results:
        key = (res["区域"], res["目标气体"])
        groups.setdefault(key, []).append(res)
    for key, rs in groups.items():
        bases = set(r["口径"][:4] for r in rs)
        if "2019" in bases and "2026" in bases:
            gas = key[1]
            if gas in LEL_2019 and gas in LEL_2026:
                n = round((LEL_2019[gas] / LEL_2026[gas] - 1) * 100, 1)
                msg = _MIX_MSG_FMT.format(n=n)
                for r in rs:
                    r["问题等级"].append(("注意", msg))

    out = []
    for r in results:
        lvls = r["问题等级"]
        r["问题"] = [txt for _lv, txt in lvls]
        del r["问题等级"]
        if any(lv == "严重" for lv, _t in lvls):
            r["等级"] = "严重"
        elif any(lv == "注意" for lv, _t in lvls):
            r["等级"] = "注意"
        else:
            r["等级"] = "正常"
        out.append(r)
    return out


def _check_one(row, today_d):
    problems = []  # [(等级, 文字)]

    def add(level, text):
        problems.append((level, text))

    # ---- 口径 ----
    basis_col = _s(row.get("LEL口径"))
    std = _s(row.get("执行标准"))
    make_d = _parse_date(row.get("制造日期"))
    if basis_col in ("2019", "2026"):
        basis = basis_col
    elif "—2026" in std or "-2026" in std:
        basis = "2026"
    elif "—2019" in std or "-2019" in std:
        basis = "2019"
    elif make_d and make_d >= date(2027, 8, 1):
        basis = "2026（按制造日期推定）"
        add("注意", "口径是按制造日期推定的，请对说明书核对爆炸下限取值")
    elif make_d:
        basis = "2019（按制造日期推定）"
        add("注意", "口径是按制造日期推定的，请对说明书核对爆炸下限取值")
    else:
        basis = "未知"
        add("注意", "不知道按哪版爆炸下限换算")
    basis_year = basis[:4]
    calc_basis = basis_year if basis_year in ("2019", "2026") else "2019"
    other_year = "2026" if calc_basis == "2019" else "2019"

    # ---- 气体 ----
    gas_name, tip = norm_gas(row.get("目标气体"))
    if tip:
        add("提示", tip)
    table = _basis_table(calc_basis)
    gas_in_current = gas_name in table
    if calc_basis == "2026" and not gas_in_current:
        add("注意", "新标表7未列该气体，爆炸下限要看说明书里生产者确定的值（5.30.5）")

    # ---- 甲醇专门提醒 ----
    if gas_name == "甲醇":
        add("注意", "甲醇新标爆炸下限 6.0% 比旧标 5.5% 高，同样的%LEL设定值在新口径下对应的浓度更高（报警更晚）")

    # ---- 设定值换算 ----
    low_pct = _float(row.get("低限设定值%LEL"))
    high_pct = _float(row.get("高限设定值%LEL"))
    if gas_in_current:
        low_vol = round(to_vol(gas_name, low_pct, calc_basis), 6) if low_pct is not None else None
        high_vol = round(to_vol(gas_name, high_pct, calc_basis), 6) if high_pct is not None else None
    else:
        low_vol = None
        high_vol = None
    shift_other = round(shift(gas_name, low_pct, calc_basis, other_year), 6) \
        if (low_pct is not None and gas_in_current) else None

    # ---- 2026 版设定值范围 ----
    if calc_basis == "2026" and low_pct is not None:
        if not setpoint_ok(_s(row.get("场所类型")), low_pct, high_pct):
            add("注意", "设定值超出 GB 15322.1-2026 5.7.1 范围")

    # ---- 传感器寿命 ----
    use_d = _parse_date(row.get("投用日期"))
    sensor_due = ""
    life_years = _float(row.get("传感器使用期限年"))
    if life_years is None:
        default_years = 5 if _s(row.get("场所类型")) == "家用" else 3
        life_years = default_years
        add("提示", "台账没填说明书里的传感器使用期限，按 CJJ/T 146-2011 表3.1.3 探测器使用寿命默认 {n} 年（从验收算），以说明书和当地规定为准".format(n=default_years))
    if use_d:
        due = _add_years(use_d, int(life_years)) if float(life_years).is_integer() \
            else _add_days_years(use_d, life_years)
        sensor_due = _fmt_date(due)
        if today_d:
            if due <= today_d:
                add("严重", "传感器已到使用期限（CJJ/T 146-2011 第6.0.3条：不得超期使用）")
            elif due <= today_d + timedelta(days=90):
                add("注意", "传感器使用期限 90 天内到期")

    # ---- 年度检验 ----
    last_chk = _parse_date(row.get("上次检验日期"))
    kind = _s(row.get("场所类型"))
    next_chk = ""
    if kind != "家用":
        if last_chk:
            next_chk_d = _add_months(last_chk, 12)
            next_chk = _fmt_date(next_chk_d)
            if today_d and next_chk_d <= today_d:
                add("严重", "年度检验已超期（CJJ/T 146-2011 第6.0.7条：每年检验一次）")
        else:
            add("注意", "台账没有检验记录")
    else:
        # 家用：投用满 3 年且无检验记录 -> 至少提醒一次
        if use_d and not last_chk and today_d and _add_years(use_d, 3) <= today_d:
            add("注意", "家用探测器满 3 年应至少检验一次（第6.0.6条），台账没有记录")

    # ---- 标定 ----
    cal_vol = _float(row.get("标定气浓度%vol"))
    cal_exp = _float(row.get("标定期望读数%LEL"))
    if cal_vol is not None and cal_exp is not None and gas_in_current:
        exp_now = to_lel(gas_name, cal_vol, calc_basis)
        if abs(cal_exp - exp_now) <= 0.5:
            pass
        else:
            exp_other = shift(gas_name, to_lel(gas_name, cal_vol, calc_basis), calc_basis, other_year)
            exp_other = to_lel(gas_name, cal_vol, other_year) if gas_name in _basis_table(other_year) else None
            if exp_other is not None and abs(cal_exp - exp_other) <= 0.5:
                add("严重", "标定期望读数是按{old}口径算的（本口径应为 {x}%LEL），会把表调偏".format(
                    old="旧" if calc_basis == "2026" else "另一",
                    x=round(exp_now, 1)))
            else:
                add("注意", "标定期望读数和按本口径算的 {x}%LEL 不符".format(x=round(exp_now, 1)))

    return {
        "位号": _s(row.get("位号")),
        "区域": _s(row.get("区域")),
        "目标气体": gas_name,
        "口径": basis,
        "低限%vol": low_vol,
        "高限%vol": high_vol,
        "低限换算另一口径%LEL": shift_other,
        "传感器到期日": sensor_due,
        "下次检验日": next_chk,
        "问题": [],           # 由 check_rows 填
        "问题等级": problems,  # 由 check_rows 处理后删除
    }


def _add_days_years(d, years):
    """非整数年的期限：一年按 365 天近似（保留原日不可加时）。"""
    return d + timedelta(days=round(years * 365))


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def _cmd_table(_args):
    print("气体\t2019版LEL(%vol)\t2026版LEL(%vol)\t同浓度新口径读数变化%")
    for name, v19 in LEL_2019.items():
        if name in LEL_2026:
            change = "{:.1f}".format((v19 / LEL_2026[name] - 1) * 100)
            print("{}\t{}\t{}\t{}".format(name, v19, LEL_2026[name], change))
        else:
            print("{}\t{}\t{}\t{}".format(name, v19, "新表未列", "新表未列（看说明书）"))


def _fmt_num(v, nd):
    s = ("{:." + str(nd) + "f}").format(v)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def _cmd_convert(args):
    val = float(args.value)
    v = to_vol(args.gas, val, args.frm)
    s = shift(args.gas, val, args.frm, args.to)
    if v is None or s is None:
        print("该气体在所查口径的表里找不到，无法换算", file=sys.stderr)
        return 2
    print("本口径({})%vol：{}".format(args.frm, _fmt_num(v, 3)))
    print("换算到{}口径：%LEL {}".format(args.to, _fmt_num(s, 1)).replace("%LEL ", ""))
    return 0


def _cmd_calgas(args):
    gas, cal = args.gas, float(args.cal)
    e19 = to_lel(gas, cal, "2019")
    e26 = to_lel(gas, cal, "2026")
    print("2019 口径应显示：{:.1f}%LEL".format(e19) if e19 is not None else "2019 口径：表里没有该气体")
    print("2026 口径应显示：{:.1f}%LEL".format(e26) if e26 is not None else "2026 口径：新表未列该气体")
    return 0


def _cmd_template(args):
    with open(args.path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_FIELDS)
    print("已生成模板：{}".format(args.path))
    return 0


def _cmd_check(args):
    with open(args.csv_file, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    today = args.today or _fmt_date(date.today())
    results = check_rows(rows, today)

    counts = {"严重": 0, "注意": 0, "正常": 0}
    for r in results:
        counts[r["等级"]] += 1

    os.makedirs(args.out, exist_ok=True)

    # summary.csv
    with open(os.path.join(args.out, "summary.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["位号", "区域", "目标气体", "口径", "低限%vol", "高限%vol",
                    "低限换算另一口径%LEL", "传感器到期日", "下次检验日", "等级", "问题"])
        for r in results:
            w.writerow([
                r["位号"], r["区域"], r["目标气体"], r["口径"],
                _fmt_num(r["低限%vol"], 4) if r["低限%vol"] is not None else "",
                _fmt_num(r["高限%vol"], 4) if r["高限%vol"] is not None else "",
                _fmt_num(r["低限换算另一口径%LEL"], 2) if r["低限换算另一口径%LEL"] is not None else "",
                r["传感器到期日"], r["下次检验日"], r["等级"], "；".join(r["问题"]),
            ])

    # report.md
    lines = []
    lines.append("# 可燃气体探测器台账体检报告")
    lines.append("")
    lines.append("- 体检日期（today）：{}".format(today))
    lines.append("- 台账文件：{}".format(args.csv_file))
    lines.append("- 探测器台数：{}".format(len(results)))
    lines.append("")
    lines.append("## 统计")
    lines.append("")
    lines.append("| 等级 | 数量 |")
    lines.append("| --- | --- |")
    lines.append("| 严重 | {} |".format(counts["严重"]))
    lines.append("| 注意 | {} |".format(counts["注意"]))
    lines.append("| 正常 | {} |".format(counts["正常"]))
    lines.append("")
    for level in ("严重", "注意"):
        sub = [r for r in results if r["等级"] == level]
        if sub:
            lines.append("## {}（{} 台）".format(level, len(sub)))
            lines.append("")
            for r in sub:
                lines.append("- **{}**（{}，{}）：{}".format(
                    r["位号"], r["区域"], r["目标气体"], "；".join(r["问题"])))
            lines.append("")
    lines.append("## 逐行明细")
    lines.append("")
    lines.append("| 位号 | 区域 | 目标气体 | 口径 | 低限%vol | 高限%vol | 换算另一口径%LEL | 传感器到期日 | 下次检验日 | 等级 | 问题 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in results:
        def _c(v, nd):
            return _fmt_num(v, nd) if v is not None else ""
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["位号"], r["区域"], r["目标气体"], r["口径"],
            _c(r["低限%vol"], 4), _c(r["高限%vol"], 4), _c(r["低限换算另一口径%LEL"], 2),
            r["传感器到期日"], r["下次检验日"], r["等级"],
            "；".join(r["问题"]).replace("|", "／")))
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    # result.json
    payload = {"today": today, "counts": counts, "rows": results}
    with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("体检完成：共 {} 台，严重 {}，注意 {}，正常 {}。".format(
        len(results), counts["严重"], counts["注意"], counts["正常"]))
    print("输出目录：{}".format(os.path.abspath(args.out)))
    if args.strict and counts["严重"] > 0:
        return 1
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="可燃气体探测器 LEL 新旧口径换算与台账体检")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("table", help="打印两版爆炸下限对照表")

    pc = sub.add_parser("convert", help="%%LEL 与 %%vol 之间换算")
    pc.add_argument("gas")
    pc.add_argument("value")
    pc.add_argument("--from", dest="frm", default="2019", choices=["2019", "2026"])
    pc.add_argument("--to", dest="to", default="2026", choices=["2019", "2026"])

    pg = sub.add_parser("calgas", help="给定标定气浓度，给出两种口径下应显示的 %%LEL")
    pg.add_argument("gas")
    pg.add_argument("cal")

    pt = sub.add_parser("template", help="写出示例 CSV 模板")
    pt.add_argument("path")

    pk = sub.add_parser("check", help="台账体检")
    pk.add_argument("csv_file")
    pk.add_argument("--out", required=True)
    pk.add_argument("--today", default="")
    pk.add_argument("--strict", action="store_true")

    args = p.parse_args(argv)
    if args.cmd == "table":
        _cmd_table(args)
        return 0
    if args.cmd == "convert":
        return _cmd_convert(args)
    if args.cmd == "calgas":
        return _cmd_calgas(args)
    if args.cmd == "template":
        return _cmd_template(args)
    if args.cmd == "check":
        return _cmd_check(args)
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())