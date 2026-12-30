import asyncio
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from sau_commands import history as h
from sau_cli import build_parser


class HistoryTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.object(Path, "home", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def test_three_reports(self):
        for site in h.PAGES:
            with self.subTest(site=site):
                src = self.root / (site + ".csv")
                src.write_text(
                    "脱敏报表\n账号,标题,发布时间,状态,视频ID,点赞,评论,播放量,分享,收藏\n"
                    "示例,作品A,2025-01-01,已发布,00123,0,--,1.2万,8,\n"
                    "示例,作品B,2025-01-02,审核中,009,1,2,3,4,5\n"
                    "其他,作品C,2025-01-01,已发布,003,9,8,7,6,5\n", encoding="utf-8-sig")
                args = build_parser().parse_args(["history", site, "--account", "示例", "--report", str(src)])
                self.assertEqual(asyncio.run(h.run(args)), 0)
                out = max(self.root.rglob("*.json"))
                rows = json.loads(out.read_text())
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual((row["platform"], row["id"], row["plays"], row["likes"]),
                                 (site, "00123", 12000, 0))
                for field in ("comments", "favorites", "reads", "url"):
                    self.assertIsNone(row[field])
                self.assertEqual(out.stat().st_mode & 0o777, 0o600)
                self.assertEqual(out.parent.stat().st_mode & 0o777, 0o700)

    def test_status_link_and_csv(self):
        data = {"title": "=test", "published_at": "2025-01-01", "url":
                "https://www.xiaohongshu.com/explore/abc123?sample=omit"}
        def normalize(confirmed):
            return h.normalize(data, "xiaohongshu", "示例", "now", confirmed)
        self.assertIsNone(normalize(False))
        row = normalize(True)
        self.assertEqual(row["id"], "abc123")
        self.assertNotIn("?", row["url"])
        with h.export([row], "csv").open(encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.DictReader(f))["title"], "'=test")
        data["status"] = "草稿"
        self.assertIsNone(normalize(True))

    def test_xlsx(self):
        import openpyxl
        book = openpyxl.Workbook()
        book.active.append(["笔记标题", "发布时间", "阅读量", "笔记ID"])
        book.active.append(["作品", "2025-01-01", 70, 12345678912345678])
        path = self.root / "sample.xlsx"
        book.save(path)
        rows = list(h.report(path))
        item = h.normalize(rows[0], "xiaohongshu", "示例", "now", True)
        self.assertEqual(item["reads"], 70)
        self.assertIsNone(item["id"])

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            h.canonical(["点赞", "点赞数"])
        with self.assertRaises(ValueError):
            list(h.records(iter([["发布时间", "未知"]])))
        with self.assertRaises(ValueError):
            asyncio.run(h.live("douyin", "示例", self.root / "missing.json"))

    def test_invalid_dates_and_missing_values(self):
        for value in ("-", "--", "1,2", "2.1%", "不可见", None, "3万+"):
            self.assertIsNone(h.count(value))
        self.assertEqual(h.count("1,200"), 1200)
        for date in ("2025-02-30", "2099-01-01", "", "未知"):
            row = {"published_at": date, "title": "示例", "status": "已发布"}
            self.assertIsNone(h.normalize(row, "douyin", "示例", "now"))

    def test_video_channel_offline_only(self):
        with self.assertRaisesRegex(ValueError, "仅支持"):
            asyncio.run(h.live("tencent", "示例", self.root / "tencent_example.json"))

    def test_filter_and_no_write(self):
        src = self.root / "report.tsv"
        src.write_text("作品标题\t发布时间\t作品ID\n示例\t2025-01-01\t001\n", encoding="utf-8")
        args = build_parser().parse_args(["history", "douyin", "--account", "示例",
                                          "--report", str(src), "--published-only", "--id", "002"])
        with self.assertRaises(ValueError):
            asyncio.run(h.run(args))
        self.assertFalse(list(self.root.rglob("*.json")))

    def test_account_mismatch(self):
        page = mock.Mock()
        area = mock.AsyncMock()
        area.is_visible.return_value = True
        area.inner_text.return_value = "其他账号"
        page.locator.return_value.all = mock.AsyncMock(return_value=[area])
        page.locator.return_value.get_by_text.return_value.first.wait_for = mock.AsyncMock()
        with self.assertRaises(ValueError):
            asyncio.run(h.verify_identity(page, "示例"))
