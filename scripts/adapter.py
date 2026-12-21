"""本地课表适配器。仅用标准库，不联网，不执行输入内容。"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROFILE_KEYS = {"id", "name", "campus", "term", "timezone", "first_monday", "weeks",
                "periods", "exceptions", "columns", "modules"}
REQUIRED = {"code", "title", "day", "start", "end", "weeks"}
OPTIONAL = {"room", "teacher"}
MODULES = {
    "timetable": ("本地课表", "本地导入", "校历、星期、节次、单双周、冲突、调休、删除"),
    "exams": ("考试安排", "先做虚构文件适配", "校方允许的个人导出、延期、取消、过期清理"),
    "reminders": ("上课提醒", "本地扩展", "用户开启后才调度，校时、权限拒绝、撤销与重复提醒"),
    "notices": ("公告", "仅做模拟", "核实公开订阅许可、署名、更新频率和撤稿处理"),
    "library": ("图书馆", "仅做模拟", "核实馆方授权范围。检索、借阅记录和续借分开评估"),
    "grades": ("成绩", "仅做模拟", "本人范围、处理依据、有效期、退出清除、锁屏隐藏"),
    "rooms": ("空教室", "仅做模拟", "仅允许有依据的可用性数据，无人员轨迹，不推断个人行程"),
    "utilities": ("生活缴费", "仅做说明", "仅规划经核实的官方入口，不收款、不代付、不读交易记录"),
    "calendar": ("系统日历", "本地扩展", "区分预览与写入，用户确认、事件去重、撤销只清理本应用事件"),
}
SENSITIVE = re.compile(
    r"(?i)https?://|://|www\.|(?:^|[^a-z])(?:password|passwd|cookies?|token|bearer|secret|"
    r"api[_ -]?key|sessionid|authorization|student[_ -]?(?:id|no)|phone|email)(?:$|[^a-z])|"
    r"学号|学生姓名|身份证|手机号|邮箱|密码|验证码|密钥|令牌|凭证|(?<!\d)1[3-9]\d{9}(?!\d)|"
    r"\b\d{17}[\dx]\b|[^\s@]+@[^\s@]+\.[^\s@]+|[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]"
)
CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
WEEK = re.compile(r"([1-9][0-9]?)(?:-([1-9][0-9]?))?(?:周?\(([单双])\)|([单双])周?|周([单双])|周)?")
LIMIT = 1024 * 1024


class Invalid(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Invalid(message)


def clean(value, field, *, optional=False, size=72):
    require(isinstance(value, str) and len(value) <= size, f"{field} 应为不超过 {size} 字符的文本")
    require(not SENSITIVE.search(value), f"{field} 含疑似隐私、凭据、网址或控制符，请改用虚构样例")
    value = value.strip()
    require((optional or value) and not value.startswith(("=", "+", "-", "@")), f"{field} 为空或疑似公式")
    return value


def local_path(path):
    raw = str(path).replace("\\", "/")
    require(not raw.startswith("//") and "://" not in raw, "请使用普通本地路径")
    # 允许本地盘符，拒绝 URI 和 NTFS 备用数据流。
    require(":" not in re.sub(r"^[A-Za-z]:/", "", raw), "请使用普通本地路径")
    return Path(path)


def read_local(path, size):
    path = local_path(path)
    require(Path(path).is_file(), "输入须为现有普通文件")
    with Path(path).open("rb") as f:
        data = f.read(size + 1)
    require(len(data) <= size, f"输入大小超过 {size} 字节")
    return data.decode("utf-8-sig")


def unique_keys(pairs):
    out = dict(pairs)
    require(len(out) == len(pairs), "JSON 字段重复")
    return out


def day_date(s):
    require(isinstance(s, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s), "日期须为 YYYY-MM-DD")
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise Invalid("日期不存在") from None


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_profile(path):
    obj = json.loads(read_local(path, 65536), object_pairs_hook=unique_keys)
    require(type(obj) is dict and set(obj) == PROFILE_KEYS, "学校配置缺字段或含未认可字段，请核对示例")
    for key in ("name", "campus", "term", "id"):
        obj[key] = clean(obj[key], key, size=40)
    require(re.fullmatch(r"[a-z][a-z0-9]{2,29}", obj["id"]), "id 需为 3–30 位小写字母与数字，字母开头")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", obj["term"]), "学期标识无效")
    zone = clean(obj["timezone"], "timezone")
    require(re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", zone), "时区格式无效")
    if zone not in ("Asia/Shanghai", "UTC"):
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise Invalid("时区名称错误或本机缺少 IANA 时区数据，请先核实") from None
    obj["timezone"] = zone
    first = day_date(obj["first_monday"])
    require(1900 <= first.year <= 9900 and first.isoweekday() == 1, "第一教学周的起点必须是周一")
    count = obj["weeks"]
    require(type(count) is int and 1 <= count <= 52, "原型支持 1–52 个教学周")
    periods = obj["periods"]
    require(isinstance(periods, list) and 1 <= len(periods) <= 24, "原型支持每天 1–24 节")
    last = "00:00"
    for i, times in enumerate(periods, 1):
        require(type(times) is list and len(times) == 2 and
                all(type(t) is str and CLOCK.fullmatch(t) for t in times), f"第 {i} 节时间须为两项 HH:MM")
        require(last <= times[0] < times[1], f"第 {i} 节时间倒置或重叠")
        last = times[1]
    changes = obj["exceptions"]
    require(type(changes) is dict, "调休日需按日期映射")
    for actual, ref in changes.items():
        for d in [actual] if ref is None else [actual, ref]:
            require(0 <= (day_date(d) - first).days < count * 7, "调休日期超出学期")
        require(actual != ref, "调休目标与来源重复")
    cols = obj["columns"]
    require(type(cols) is dict and REQUIRED <= set(cols) <= REQUIRED | OPTIONAL, "列映射缺必填项或有额外字段")
    obj["columns"] = {k: clean(v, "列名", size=36) for k, v in cols.items()}
    require(len(set(obj["columns"].values())) == len(cols), "列名不可重复")
    mods = obj["modules"]
    require(type(mods) is list and all(type(m) is str and m in MODULES for m in mods) and
            "timetable" in mods and len(mods) == len(set(mods)), "功能项未知、重复或缺少 timetable")
    return obj


def school_spec(p):
    # 摘要用于防止校历误配，不授予访问权限，也不能证明文件来源。
    public = {k: v for k, v in p.items() if k not in {"columns", "modules"}}
    public["calendar_id"] = hashlib.sha256(canonical(public).encode()).hexdigest()
    return public


def week_numbers(raw, count):
    raw = raw.strip().translate(str.maketrans("，、；;（）：~～–—", ",,,,():----"))
    result = set()
    for unit in raw.split(","):
        match = WEEK.fullmatch(unit.strip())
        require(match, "周次表达式无法识别")
        a, b, suffix1, suffix2, suffix3 = match.groups()
        start, end = int(a), int(b or a)
        require(1 <= start <= end <= count, "周次范围倒置或越界")
        parity = suffix1 or suffix2 or suffix3
        selected = {n for n in range(start, end + 1)
                    if not parity or n % 2 == (1 if parity == "单" else 0)}
        require(selected, "该单双周范围没有有效周次")
        require(selected.isdisjoint(result), "同一行的周次范围相互重叠")
        result.update(selected)
    return result


def weekday(s):
    s = re.sub(r"^(星期|周)", "", s)
    if s in ("天", "日"):
        return 7
    if len(s) == 1 and s in "一二三四五六":
        return "一二三四五六".index(s) + 1
    require(re.fullmatch(r"[1-7]", s), "星期应为 1–7 或周一至周日")
    return int(s)


def convert(p, csv_file):
    reader = csv.reader(io.StringIO(read_local(csv_file, LIMIT), newline=""), strict=True)
    headers = [clean(x, "CSV 列名", size=36) for x in next(reader, [])]
    require(len(headers) == len(set(headers)) and set(headers) == set(p["columns"].values()),
            "CSV 表头缺少、重复或包含未映射列，先移除真实身份等无关列")
    indexes = {k: headers.index(name) for k, name in p["columns"].items()}
    cells = defaultdict(set)
    rows = 0
    slots = 0
    first = day_date(p["first_monday"])
    for values in reader:
        if not values:
            continue
        rows += 1
        try:
            require(rows <= 1500, "课程行数超过 1500")
            require(len(values) == len(headers), "字段数量不匹配，含英文逗号的单元格要用双引号括起")
            row = {key: clean(values[i], key, optional=key in OPTIONAL) for key, i in indexes.items()}
            require(all(re.fullmatch(r"[1-9][0-9]?", row[k]) for k in ["start", "end"]), "节次须为正整数")
            a, b = int(row["start"]), int(row["end"])
            require(1 <= a <= b <= len(p["periods"]), "节次倒置或越界")
            day = weekday(row["day"])
            weeks = week_numbers(row["weeks"], p["weeks"])
            ident = (row["code"], row["title"], row.get("teacher", ""), row.get("room", ""))
            slots += len(weeks) * (b - a + 1)
            require(slots <= 24000, "课程总节数超出原型容量")
            for week in weeks:
                ref = (first + timedelta(days=(week - 1) * 7 + day - 1)).isoformat()
                cell = cells[ref, ident]
                units = set(range(a, b + 1))
                require(cell.isdisjoint(units), "同一门课出现重复节次，请核实后再导入")
                cell.update(units)
        except Invalid as e:
            raise Invalid(f"CSV 第 {reader.line_num} 行，{e}") from None
    require(rows, "空表不能作为新快照")
    # 先按教学日展开，再合并连续课节，避免把不同周的课拼起来。
    by_date = defaultdict(list)
    for (day, ident), units in sorted(cells.items()):
        spans = []
        for period in sorted(units):
            if spans and spans[-1][1] + 1 == period:
                spans[-1][1] = period
            else:
                spans.append([period, period])
        code, title, teacher, room = ident
        for a, b in spans:
            by_date[day].append(dict(code=code, title=title, teacher=teacher, room=room, start=a, end=b))
    events, conflict_days = [], set()
    for i in range(p["weeks"] * 7):
        actual = (first + timedelta(days=i)).isoformat()
        # 调课只查一次基础日程，原日期停课也仍能用于补课。
        ref = p["exceptions"].get(actual, actual)
        occupied = 0
        for event in sorted(by_date.get(ref, []), key=lambda e: (e["start"], e["end"], e["code"])):
            if event["start"] <= occupied:
                conflict_days.add(actual)
            occupied = max(occupied, event["end"])
            events.append(dict(date=actual, **event))
            require(len(events) <= 3000, "学期安排超过 3000 条")
    require(events, "调休日处理后为空，禁止替换旧课表")
    result = dict(format="campus-local-1", school=p["id"], term=p["term"],
                  calendar_id=school_spec(p)["calendar_id"], events=events)
    require(len((canonical(result) + "\n").encode()) <= LIMIT, "结果超过 1 MiB，请缩小样例")
    return result, dict(rows=rows, events=len(events), conflict_days=len(conflict_days))
