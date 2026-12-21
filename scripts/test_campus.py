"""运行 python -B scripts/test_campus.py。测试无需连接学校或安装 Android SDK。"""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import adapter as a
import campus

HERE = Path(__file__).resolve().parent
EX = campus.ASSETS / "examples"
HEADER = (EX / "breeze/courses.csv").read_text(encoding="utf-8").splitlines()[0] + "\n"


class CampusTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        self.profile = EX / "breeze/profile.json"
        self.csv = EX / "breeze/courses.csv"
        self.school = a.load_profile(self.profile)

    def make(self, path, text):
        f = self.temp / path
        f.write_text(text, encoding="utf-8")
        return f

    def rows(self, *records):
        return a.convert(self.school, self.make("demo.csv", HEADER + "\n".join(records)))[0]["events"]

    def run_cli(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "-B", str(HERE / "campus.py"), *map(str, args)],
            cwd=self.temp, env=dict(os.environ, PYTHONUTF8="1"), timeout=15,
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout + result.stderr

    def test_two_realistic_fixtures(self):
        for key, rows, events, clashes in [("breeze", 8, 78, 1), ("island", 7, 92, 0)]:
            p = a.load_profile(EX / key / "profile.json")
            package, stats = a.convert(p, EX / key / "courses.csv")
            self.assertEqual(stats, dict(rows=rows, events=events, conflict_days=clashes))
            self.assertEqual(package["school"], key)
            self.assertEqual(len(package["events"]), events)
            if key == "island":
                self.assertTrue(all(not e["teacher"] and e["date"] != "2027-03-19" for e in package["events"]))
                self.assertTrue(any(e["end"] == 10 for e in package["events"]))

    def test_makeup_references_original_and_keeps_clashes(self):
        events = a.convert(self.school, self.csv)[0]["events"]
        def codes(day):
            return [x["code"] for x in events if x["date"] == day]
        self.assertEqual(codes("2027-03-03"), [])
        self.assertEqual(codes("2027-03-06"), ["S03"])
        self.assertEqual(codes("2027-03-05"), ["E02", "E03"])
        self.assertEqual(codes("2027-03-10"), ["S04"])

    def test_cross_week_exceptions_are_one_hop(self):
        self.school["exceptions"] = {"2027-03-01": "2027-03-08", "2027-03-08": "2027-03-01"}
        e = self.rows("A,单周,,,周一,2,3,1", "B,双周,,,1,2,3,2")
        self.assertEqual([(x["date"], x["code"]) for x in e], [("2027-03-01", "B"), ("2027-03-08", "A")])

    def test_merge_only_adjacent_same_identity_and_date(self):
        e = self.rows("A,甲,乙,,一,1,1,1-2", "A,甲,乙,,1,2,3,1", "A,甲,丙,,1,4,4,1",
                      "A,甲,乙,,星期一,5,5,1", "A,甲,乙,另楼,1,6,6,1")
        self.assertEqual([(x["start"], x["end"]) for x in e], [(1, 3), (4, 4), (5, 5), (6, 6), (1, 1)])
        self.assertEqual(e[0]["teacher"], "乙")

    def test_week_and_day_formats(self):
        self.assertEqual(a.week_numbers("1～5周（单），6-10双周、11", 16), {1, 3, 5, 6, 8, 10, 11})
        self.assertEqual(a.week_numbers("2-7周双", 8), {2, 4, 6})
        self.assertEqual([a.weekday(k) for k in ("1", "周二", "三", "星期四", "周5", "六", "星期天", "周日")],
                         [1, 2, 3, 4, 5, 6, 7, 7])
        for bad in ("0", "17", "8-3", "1-2,2", "1-2周单周", "1双", "3(单", "", "1--2", "3,"):
            with self.assertRaises(a.Invalid):
                a.week_numbers(bad, 16)

    def test_reject_invalid_rows_and_empty_snapshots(self):
        good = "A,课,甲,B,周一,3,4,1-3"
        for rows in [(), (good, good), (good.replace("3,4", "4,3"),), (good.replace("3,4", "1,9"),),
                     ("A,课,,,,,,",), (good.replace("周一", "8"),), (good + ",extra",),
                     ("A,=x,,,1,1,2,1",)]:
            with self.assertRaises(a.Invalid):
                self.rows(*rows)

    def test_cancelled_only_snapshot(self):
        self.school["exceptions"] = {"2027-03-03": None}
        with self.assertRaises(a.Invalid):
            self.rows("A,甲,,,3,1,2,1")

    def test_reject_extra_and_duplicate_headers(self):
        for h in [HEADER.replace("课程号", "教师"), HEADER.replace("教师", "账号"), "学号," + HEADER]:
            with self.assertRaises(a.Invalid):
                a.convert(self.school, self.make("bad.csv", h + "A,课,甲,B,周一,3,4,1-3"))

    def test_reject_bad_configs(self):
        for key, value in [
            ("weeks", True), ("weeks", 53), ("id", "../demo"), ("first_monday", "2027-03-02"),
            ("first_monday", "2027-02-29"), ("timezone", "Imaginary/Neverland"), ("modules", ["grades"]),
            ("periods", [["08:00", "09:00"], ["08:55", "09:40"]]), ("periods", [["8:00", "10:00"]]),
            ("exceptions", {"2027-03-01": "2027-03-01"}), ("exceptions", {"2027-02-28": None}),
            ("login", "extra"), ("name", "https://example.invalid"), ("name", "\ud800"),
            ("columns", dict(self.school["columns"], student="账号")),
            ("columns", dict(self.school["columns"], teacher="课程")),
        ]:
            with self.subTest(key), self.assertRaises(a.Invalid):
                a.load_profile(self.make("invalid.json", json.dumps(dict(self.school, **{key: value}))))
        with self.assertRaises(a.Invalid):
            a.load_profile(self.make("invalid.json", '{"id":"abc",' + json.dumps(self.school)[1:]))

    def test_size_and_location_guards(self):
        with self.assertRaises(a.Invalid):
            a.convert(self.school, self.make("big.csv", "A" * (a.LIMIT + 1)))
        for path in ("//server/share/file", r"\\server\share\file", "abc.json:other", "https://example.invalid"):
            with self.assertRaises(a.Invalid):
                a.local_path(path)
        with self.assertRaises(a.Invalid):
            campus.new_target(str(campus.ROOT / "private"))
        with self.assertRaises(a.Invalid):
            self.rows(*(f"C{i},课,,,1,1,1,1-16" for i in range(190)))

    def test_fingerprint_changes_when_timing_changes(self):
        spec = a.school_spec(self.school)
        other = copy.deepcopy(self.school)
        other["modules"] = ["timetable"]
        other["columns"]["code"] = "ID"
        self.assertEqual(a.school_spec(other), spec)
        other["periods"][0][0] = "07:55"
        self.assertNotEqual(a.school_spec(other)["calendar_id"], spec["calendar_id"])

    def test_cli_no_input_echo_no_output_on_error(self):
        csv = self.make("bad.csv", HEADER + "A,token=sample-not-a-secret,,,1,1,2,1")
        out = self.temp / "private.json"
        message = self.run_cli("convert", "--profile", self.profile, "--csv", csv, "--out", out, ok=False)
        self.assertNotIn("sample-not-a-secret", message)
        self.assertFalse(out.exists())
        bad = self.make("bad.json", '{"id":"abc"')
        self.run_cli("project", "--profile", bad, "--out", "bad", ok=False)
        self.assertFalse((self.temp / "bad").exists())

    def test_cli_workflow_no_overwrite_no_private_data_in_project(self):
        self.run_cli("init", "--out", "学校")
        cfg = self.temp / "学校/profile.json"
        new = dict(self.school, id="custom08", name="示例校", term="2027-B")
        cfg.write_text(json.dumps(new), encoding="utf-8")
        source = self.make("示例.csv", "\ufeff" + HEADER + "X,纸面工程,虚构样本甲,教室,1,1,2,1")
        data = ("--profile", cfg, "--csv", source)
        self.assertNotIn("纸面工程", self.run_cli("check", *data))
        self.run_cli("project", "--profile", cfg, "--out", "android")
        root = self.temp / "android"
        self.run_cli("project", "--profile", cfg, "--out", root, ok=False)
        files = list(x for x in root.rglob("*") if x.is_file())
        content = "\n".join(x.read_text(encoding="utf-8") for x in files)
        self.assertIn("dev.campus.practice.scustom08", content)
        for marker in ("__SCHOOL__", "纸面工程", "虚构样本甲"):
            self.assertNotIn(marker, content)
        app = root / "app/src/main"
        manifest = ET.parse(app / "AndroidManifest.xml").getroot()
        self.assertFalse(any(child.tag.startswith("uses-permission") for child in manifest))
        self.assertEqual(manifest.find("application").get("{http://schemas.android.com/apk/res/android}allowBackup"), "false")
        spec = json.loads((app / "assets/school.json").read_bytes())
        self.assertEqual(set(spec), set(new) - {"columns", "modules"} | {"calendar_id"})
        self.run_cli("convert", *data, "--out", app / "assets/private.json", ok=False)
        target = self.temp / "数据.json"
        self.run_cli("convert", *data, "--out", target)
        saved = target.read_bytes()
        self.assertEqual(json.loads(saved)["calendar_id"], spec["calendar_id"])
        self.assertEqual(json.loads(saved)["events"][0]["teacher"], "虚构样本甲")
        self.run_cli("convert", *data, "--out", target, ok=False)
        self.assertEqual(saved, target.read_bytes())

    def test_demo_and_preview_match(self):
        self.run_cli("demo", "--out", "demo")
        root = self.temp / "demo"
        html = (root / "preview.html").read_text(encoding="utf-8")
        self.assertNotIn("__SAMPLES__", html)
        samples = json.JSONDecoder().raw_decode(html.split("const samples=", 1)[1])[0]
        self.assertEqual([v["profile"]["id"] for v in samples], ["breeze", "island"])
        for school in samples:
            dest = root / school["profile"]["id"]
            self.assertEqual(school["events"], json.loads((dest / "sample-import.json").read_bytes())["events"])
            self.assertEqual(school["profile"], json.loads((dest / "android/app/src/main/assets/school.json").read_bytes()))

    def test_personal_webapp_does_not_embed_courses_or_enable_network(self):
        out = self.temp / "我的课表.html"
        self.run_cli("webapp", "--profile", self.profile, "--out", out)
        self.run_cli("webapp", "--profile", self.profile, "--out", out, ok=False)
        self.run_cli("webapp", "--profile", self.profile, "--out", "wrong.txt", ok=False)
        html = out.read_text(encoding="utf-8")
        single = json.JSONDecoder().raw_decode(html.split("const samples=", 1)[1])[0]
        self.assertEqual(single, [dict(profile=a.school_spec(self.school), events=[], stats=None)])
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("__NOTICE__", html)
        self.assertIn("重要免责与责任限制", html)
        self.assertIn('type="file"', html)
        for s in ("高等数学", "示例教师甲", "localStorage", "fetch(", "XMLHttpRequest", "innerHTML", "__SAMPLES__"):
            self.assertNotIn(s, html)

    def test_webapp_school_name_is_data_only(self):
        cfg = dict(self.school, name="校区</script><script>1</script>")
        path = self.make("school.json", json.dumps(cfg, ensure_ascii=False))
        html = self.temp / "view.html"
        self.run_cli("webapp", "--profile", path, "--out", html)
        body = html.read_text(encoding="utf-8")
        self.assertEqual(body.count("</script>"), 1)
        school = json.JSONDecoder().raw_decode(body.split("const samples=", 1)[1])[0][0]["profile"]
        self.assertEqual(school["name"], cfg["name"])

    def test_demo_web_and_android_share_calendar(self):
        self.run_cli("demo", "--out", "two")
        for key in campus.SCHOOLS:
            dest = self.temp / "two" / key
            web = (dest / "timetable.html").read_text(encoding="utf-8")
            data = json.JSONDecoder().raw_decode(web.split("const samples=", 1)[1])[0][0]
            self.assertEqual(data["events"], [])
            android = json.loads((dest / "android/app/src/main/assets/school.json").read_bytes())
            self.assertEqual(data["profile"], android)
            self.assertEqual((dest / "android/LICENSE").read_text(encoding="utf-8"),
                             (campus.ROOT / "LICENSE").read_text(encoding="utf-8"))

    def test_distinct_week_parity_does_not_create_phantom_sessions(self):
        events = self.rows("A,课,甲,B,1,1,1,1-4单", "A,课,甲,B,1,2,2,1-4双")
        self.assertEqual([(x["start"], x["end"]) for x in events], [(1, 1), (2, 2)] * 2)

    def test_last_sunday_and_first_monday(self):
        events = self.rows("A,课,甲,B,1,1,1,1", "A,课,甲,B,日,8,8,16")
        self.assertEqual([e["date"] for e in events], ["2027-03-01", "2027-06-20"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
