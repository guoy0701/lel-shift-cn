import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import lel_shift as L  # noqa: E402

DEMO = os.path.join(ROOT, "examples", "demo_detectors.csv")


def load_demo():
    with open(DEMO, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class TableTest(unittest.TestCase):
    def test_2019_table(self):
        self.assertEqual(L.LEL_2019["甲烷"], 5.0)
        self.assertEqual(L.LEL_2019["丙烷"], 2.2)
        self.assertEqual(L.LEL_2019["丁烷"], 1.8)
        self.assertEqual(L.LEL_2019["戊烷"], 1.7)
        self.assertEqual(L.LEL_2019["甲醇"], 5.5)
        self.assertEqual(L.LEL_2019["甲苯"], 1.2)
        self.assertEqual(len(L.LEL_2019), 15)

    def test_2026_table(self):
        self.assertEqual(L.LEL_2026["甲烷"], 4.4)
        self.assertEqual(L.LEL_2026["丙烷"], 1.7)
        self.assertEqual(L.LEL_2026["丁烷"], 1.4)
        self.assertEqual(L.LEL_2026["戊烷"], 1.1)
        self.assertEqual(L.LEL_2026["庚烷"], 0.8)
        self.assertEqual(L.LEL_2026["甲醇"], 6.0)
        self.assertEqual(L.LEL_2026["乙醇"], 3.1)
        self.assertEqual(L.LEL_2026["氢气"], 4.0)
        self.assertNotIn("甲苯", L.LEL_2026)
        self.assertNotIn("二甲苯", L.LEL_2026)
        self.assertNotIn("丙酮", L.LEL_2026)
        self.assertEqual(len(L.LEL_2026), 12)

    def test_aliases(self):
        self.assertEqual(L.norm_gas("天然气")[0], "甲烷")
        self.assertEqual(L.norm_gas("CH4")[0], "甲烷")
        self.assertEqual(L.norm_gas("液化石油气")[0], "丙烷")
        self.assertEqual(L.norm_gas("LPG")[0], "丙烷")
        self.assertTrue(L.norm_gas("液化石油气")[1])  # 混合气要给提示
        self.assertEqual(L.norm_gas("异丁烷")[0], "丁烷")
        self.assertEqual(L.norm_gas("正戊烷")[0], "戊烷")


class ConvertTest(unittest.TestCase):
    def test_to_vol(self):
        self.assertAlmostEqual(L.to_vol("甲烷", 25, "2019"), 1.25, places=6)
        self.assertAlmostEqual(L.to_vol("甲烷", 25, "2026"), 1.1, places=6)
        self.assertAlmostEqual(L.to_vol("丙烷", 25, "2026"), 0.425, places=6)
        self.assertIsNone(L.to_vol("甲苯", 25, "2026"))

    def test_to_lel(self):
        self.assertAlmostEqual(L.to_lel("甲烷", 2.5, "2019"), 50.0, places=6)
        self.assertAlmostEqual(L.to_lel("甲烷", 2.5, "2026"), 56.818, places=2)
        self.assertAlmostEqual(L.to_lel("丙烷", 1.0, "2026"), 58.824, places=2)

    def test_shift(self):
        self.assertAlmostEqual(L.shift("甲烷", 20, "2019", "2026"), 22.727, places=2)
        self.assertAlmostEqual(L.shift("戊烷", 25, "2019", "2026"), 38.636, places=2)
        # 甲醇反向：新口径爆炸下限更高，同样读数对应更高浓度
        self.assertAlmostEqual(L.shift("甲醇", 25, "2019", "2026"), 22.917, places=2)


class RangeTest(unittest.TestCase):
    def test_ranges_2026(self):
        self.assertTrue(L.setpoint_ok("商业", 20, 50))
        self.assertFalse(L.setpoint_ok("商业", 30, 50))
        self.assertFalse(L.setpoint_ok("商业", 20, 60))
        self.assertTrue(L.setpoint_ok("工业", 10, 60))
        self.assertFalse(L.setpoint_ok("工业", 8, 40))
        self.assertTrue(L.setpoint_ok("管井", 20, 50))
        self.assertFalse(L.setpoint_ok("工业及商业", 5, 40))  # 要同时满足工业 10~60
        self.assertTrue(L.setpoint_ok("工业及商业", 10, 40))
        self.assertTrue(L.setpoint_ok("家用", 10, None))
        self.assertFalse(L.setpoint_ok("家用", 30, None))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.res = {r["位号"]: r for r in L.check_rows(load_demo(), "2028-03-01")}

    def test_levels(self):
        lv = {k: v["等级"] for k, v in self.res.items()}
        self.assertEqual(lv["K-01"], "严重")
        self.assertEqual(lv["K-02"], "严重")
        self.assertEqual(lv["K-03"], "严重")
        self.assertEqual(lv["H-01"], "严重")
        self.assertEqual(lv["P-01"], "注意")
        self.assertEqual(lv["P-02"], "注意")
        self.assertEqual(lv["P-03"], "注意")
        self.assertEqual(lv["W-01"], "正常")

    def test_basis(self):
        self.assertEqual(self.res["K-01"]["口径"], "2019")
        self.assertEqual(self.res["K-02"]["口径"], "2026")
        self.assertTrue(self.res["P-02"]["口径"].startswith("2026"))
        self.assertIn("推定", self.res["P-02"]["口径"])
        self.assertEqual(self.res["W-01"]["口径"], "2026")

    def test_vol(self):
        self.assertAlmostEqual(self.res["K-01"]["低限%vol"], 1.0, places=6)
        self.assertAlmostEqual(self.res["K-02"]["低限%vol"], 0.88, places=6)
        self.assertAlmostEqual(self.res["K-03"]["低限%vol"], 0.55, places=6)
        self.assertAlmostEqual(self.res["P-02"]["低限%vol"], 1.5, places=6)
        self.assertIsNone(self.res["P-03"]["低限%vol"])

    def test_dates(self):
        self.assertEqual(self.res["K-01"]["传感器到期日"], "2027-05-10")
        self.assertEqual(self.res["K-01"]["下次检验日"], "2027-05-08")
        self.assertEqual(self.res["K-02"]["传感器到期日"], "2030-10-08")
        self.assertEqual(self.res["H-01"]["传感器到期日"], "2028-02-01")
        self.assertEqual(self.res["W-01"]["下次检验日"], "2028-12-15")

    def test_problems(self):
        k2 = " ".join(self.res["K-02"]["问题"])
        self.assertIn("旧口径", k2)  # 按 2019 口径的期望读数去标 2026 口径的表
        self.assertIn("混用", " ".join(self.res["K-01"]["问题"]))
        self.assertIn("混用", k2)
        self.assertIn("范围", " ".join(self.res["P-01"]["问题"]))
        self.assertIn("表7", " ".join(self.res["P-03"]["问题"]))
        self.assertIn("甲醇", " ".join(self.res["P-02"]["问题"]))
        self.assertTrue(any("液化石油气" in p for p in self.res["K-03"]["问题"]))
        self.assertFalse(any("标定" in p for p in self.res["P-01"]["问题"]))


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "lel_shift.py")] + list(args),
                              capture_output=True, text=True, encoding="utf-8")

    def test_check_cli(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.run_cli("check", DEMO, "--out", d, "--today", "2028-03-01", "--strict")
            self.assertEqual(p.returncode, 1, p.stderr)
            for f in ("summary.csv", "report.md", "result.json"):
                self.assertTrue(os.path.exists(os.path.join(d, f)), f)
            with open(os.path.join(d, "result.json"), encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data["counts"], {"严重": 4, "注意": 3, "正常": 1})
            with open(os.path.join(d, "report.md"), encoding="utf-8") as f:
                md = f.read()
            self.assertIn("K-02", md)
            p2 = self.run_cli("check", DEMO, "--out", d, "--today", "2028-03-01")
            self.assertEqual(p2.returncode, 0, p2.stderr)

    def test_convert_cli(self):
        p = self.run_cli("convert", "甲烷", "25", "--from", "2019", "--to", "2026")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1.25", p.stdout)
        self.assertIn("28.4", p.stdout)

    def test_calgas_cli(self):
        p = self.run_cli("calgas", "甲烷", "2.5")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("50", p.stdout)
        self.assertIn("56.8", p.stdout)

    def test_table_and_template(self):
        p = self.run_cli("table")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("4.4", p.stdout)
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "t.csv")
            p = self.run_cli("template", t)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(t, encoding="utf-8-sig") as f:
                head = f.readline()
            self.assertIn("标定期望读数%LEL", head)


if __name__ == "__main__":
    unittest.main()
