#!/usr/bin/env python3
"""从指定的本地模板生成校园助手，不连接学校系统。"""
from __future__ import annotations

import argparse
import csv
import html
import json
import sys
from pathlib import Path

from adapter import MODULES, Invalid, canonical, convert, load_profile, local_path, require, school_spec

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SCHOOLS = ("breeze", "island")
ANDROID = ("settings.gradle.kts", "build.gradle.kts", "app/build.gradle.kts",
           "app/src/main/AndroidManifest.xml", "app/src/main/java/dev/campus/starter/MainActivity.kt")


def new_target(raw):
    target = local_path(raw).resolve()
    require(not target.is_relative_to(ROOT), "输出目录请放在技能包之外")
    require(not target.exists() and not Path(raw).is_symlink(), "输出已存在，请换新路径，旧数据未覆盖")
    require(not any((x / "app/src/main/AndroidManifest.xml").is_file() or
                    (x / "src/main/AndroidManifest.xml").is_file() for x in target.parents),
            "请把输出放在已有 Android 工程之外")
    return target


def put(target, content):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content.rstrip() + "\n")


def read_asset(relpath):
    return (ASSETS / relpath).read_text(encoding="utf-8")


def seed(which, dest):
    dest.mkdir(parents=True, exist_ok=False)
    for item in ("profile.json", "courses.csv"):
        put(dest / item, read_asset(f"examples/{which}/{item}"))
    put(dest / "school-review.md", read_asset("school-review.md"))


def project(p, dest):
    spec = school_spec(p)
    code = p["id"]
    files = {name: read_asset("android/" + name).replace("__SCHOOL__", code) for name in ANDROID}
    files["app/src/main/assets/school.json"] = json.dumps(spec, indent=2, ensure_ascii=False)
    # 校名只用于展示，不替换到源码或 XML 中。
    files[".gitignore"] = ".gradle/\n**/build/\n.idea/\nlocal.properties\n*.jks\n*.keystore\n*.p12\n*.csv\n*import*.json\n*.keystore.properties\nprivate*/"
    files["school-review.md"] = read_asset("school-review.md")
    plan = [
        f"# {code} · {p['term']} 开发任务",
        "",
        "这是非官方教学原型。没有读取学校系统，也未核实校方授权或上线条件。"
        "请核实导入数据的使用权限，独立测试后再作分发决定。请阅读随附的使用许可和责任说明。",
        "",
        f"学期从 {p['first_monday']} 所在周开始，共 {p['weeks']} 周。每日 {len(p['periods'])} 节，"
        f"共有 {len(p['exceptions'])} 项校历例外。",
        "",
        "| 功能 | 本轮交付边界 | 需要验证 |",
        "|---|---|---|",
    ]
    for m in p["modules"]:
        label, mode, review = MODULES[m]
        plan.append(f"| {label} | {mode} | {review} |")
    plan += [
        "",
        "仅课表已有实现。其余是待开发任务，不能据此认定获得授权。先填写 school-review.md。",
        "",
        "## 在本地运行",
        "",
        "本目录是独立 Android Gradle 项目。示例使用 JDK 17、Android SDK 36、Gradle 9.0.0。"
        "不捆绑 Gradle 可执行文件或密钥。用本机可信 Gradle 运行 gradle :app:assembleDebug。"
        "预先准备依赖后可加 --offline。首次构建可能需要从 Google 或 Maven Central 获取构建依赖。",
        "",
        "使用技能的 convert 命令在项目外生成匹配的 JSON 文件。请先用虚构样例，在系统文件选择器中选取本机文件。"
        "核对数量与日期后确认替换。清除操作只移除应用内副本，原始文件需另行管理。",
        "",
        "此版本没有联网权限、后台采集、统计、真实身份认证或云同步。应用内为单用户模式。"
        "变更学校或学期时，请重新生成工程和导入文件。多账号版本须另做隔离与迁移测试。",
        "",
        "## 校验点",
        "",
        "- 首周周一、最后一周、单双周、停课、补课、重叠课程、缺少教师的降级展示。",
        "- 用错误校区或学期的文件试导入，核对旧数据不变。取消替换和导入损坏文件也应保留旧课表。",
        "- 断网、重启、清除后重进、深浅主题、大字号、小屏和横竖屏需实测。"
        "不得将编译成功或配置校验当作上线许可。",
    ]
    files["LICENSE"] = (ROOT / "LICENSE").read_text(encoding="utf-8")
    files["PLAN.md"] = "\n".join(plan)
    dest.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        put(dest / name, body)


def summary(stats):
    print(f"已验证 {stats['rows']} 行，生成 {stats['events']} 次安排，"
          f"有冲突的日期 {stats['conflict_days']} 天。未核定授权。")


def webpage(target, samples):
    # 只允许写入示例，或包含非个人校历的空页面。转义脚本标签中的特殊字符。
    encoded = canonical(samples).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    template = read_asset("timetable.html.in")
    require(template.count("__SAMPLES__") == template.count("__NOTICE__") == 1, "页面模板不完整，请核对下载包")
    notice = html.escape((ROOT / "LICENSE").read_text(encoding="utf-8"))
    put(target, template.replace("__NOTICE__", notice).replace("__SAMPLES__", encoded))


def webapp(p, dest):
    require(dest.suffix.lower() == ".html", "网页输出请使用 .html 后缀")
    webpage(dest, [{"profile": school_spec(p), "events": [], "stats": None}])


def demo(dest):
    samples = []
    for school in SCHOOLS:
        source = ASSETS / "examples" / school
        p = load_profile(source / "profile.json")
        result, stats = convert(p, source / "courses.csv")
        samples.append((school, p, result, stats))
    dest.mkdir(parents=True, exist_ok=False)
    public = []
    for school, p, result, stats in samples:
        place = dest / school
        seed(school, place / "example")
        project(p, place / "android")
        webapp(p, place / "timetable.html")
        put(place / "sample-import.json", canonical(result))
        public.append({"profile": school_spec(p), "events": result["events"], "stats": stats})
        print(school, end="  ")
        summary(stats)
    webpage(dest / "preview.html", public)


def main():
    parser = argparse.ArgumentParser(description="跨校校园助手 · 离线工程与课表校验")
    commands = parser.add_subparsers(dest="op", required=True)
    for op, label in [("init", "复制可编辑的虚构校历和字段映射"),
                      ("project", "生成独立安卓工程和待核验清单"),
                      ("webapp", "生成空白的单文件本地课表网页"),
                      ("check", "本地检查 CSV 与校历，仅输出计数"),
                      ("convert", "校验并生成独立的本地导入文件"),
                      ("demo", "生成两校示例、Android 工程与离线预览")]:
        cmd = commands.add_parser(op, help=label)
        if op == "init":
            cmd.add_argument("--example", choices=SCHOOLS, default="breeze")
        if op in ("check", "project", "convert", "webapp"):
            cmd.add_argument("--profile", required=True)
        if op in ("check", "convert"):
            cmd.add_argument("--csv", required=True)
        if op != "check":
            cmd.add_argument("--out", required=True, help="未占用的新路径。convert 与 webapp 指定文件，其他命令指定目录")
    args = parser.parse_args()
    if args.op == "demo":
        demo(new_target(args.out))
    elif args.op == "init":
        seed(args.example, new_target(args.out))
    else:
        p = load_profile(args.profile)
        if args.op == "webapp":
            webapp(p, new_target(args.out))
            print("已生成仅含学校配置的离线页面。用浏览器打开后选择配套 JSON。")
        elif args.op == "project":
            project(p, new_target(args.out))
            print("已生成不含个人课表的 Android 工程。未连接校园服务。")
        else:
            result, stats = convert(p, args.csv)
            if args.op == "convert":
                require(args.out.lower().endswith(".json"), "输出文件请用 .json 后缀")
                target = new_target(args.out)
                put(target, canonical(result))
            summary(stats)


if __name__ == "__main__":
    try:
        main()
    except Invalid as exc:
        sys.exit("校验未通过：" + str(exc))
    except (UnicodeError, csv.Error, json.JSONDecodeError, RecursionError, ValueError):
        sys.exit("无法解析输入。请检查 UTF-8、JSON 结构、CSV 引号和字段长度。")
    except OSError as exc:
        sys.exit(f"本地文件操作失败（{type(exc).__name__}）。请检查路径、权限和空间。")
