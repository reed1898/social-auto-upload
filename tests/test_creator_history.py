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

    def test_safe_detail_links(self):
        base = "https://creator.douyin.com/creator-micro/work-management/work-detail/"
        item = "1234567890123456789"
        self.assertEqual(h.detail_link("douyin", base + item + "?sample=omit"), (item, base + item))
        self.assertIsNone(h.detail_link("douyin", base.replace(".com/", ".com.example/") + item))
        xhs = "https://creator.xiaohongshu.com/statistics/note-detail?noteId=" + "c" * 24
        self.assertEqual(h.detail_link("xiaohongshu", xhs), ("c" * 24, xhs))
        self.assertIsNone(h.detail_link("xiaohongshu", xhs + "&unexpected=1"))
        self.assertIsNone(h.detail_link("tencent", xhs))

    def test_verify_each_metric(self):
        row = dict(reads="100", likes="0", favorites="2", comments="4", shares="3")
        labels = dict(reads="98", likes="0", favorites="2", comments="4")
        self.assertEqual(h.compare_metrics(row, labels), "未确认 观看数、分享数")
        self.assertIsNone(row["reads"])
        self.assertIsNone(row["shares"])
        self.assertEqual(row["likes"], "0")
        self.assertEqual(row["comments"], "4")

    def test_report_dir(self):
        import openpyxl
        inbox = self.root / "inbox"
        inbox.mkdir(mode=0o700)
        headings = ["视频号名称", "动态描述", "视频发布时间", "转发次数", "播放次数", "视频ID"]
        data = ["示例", "作品甲", "2025-01-01 12:00", "0", "12", "001"]
        book = openpyxl.Workbook()
        book.active.append(["总计"])
        sheet = book.create_sheet()
        sheet.append(headings)
        sheet.append(data)
        book.save(inbox / "example.xlsx")
        (inbox / "example.csv").write_text(",".join(headings) + "\n" + ",".join(data), encoding="gb18030")
        (inbox / "summary.tsv").write_text("日期\t播放次数\n2025-01-01\t3")
        (inbox / "skip.xlsx").symlink_to(inbox / "example.xlsx")
        self.assertEqual(len(list(h.report_directory(inbox))), 2)
        args = build_parser().parse_args(["history", "tencent", "--account", "示例",
                                          "--published-only", "--report-dir", str(inbox)])
        self.assertEqual(asyncio.run(h.run(args)), 0)
        rows = json.loads(next(self.root.rglob("*.json")).read_text())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["shares"], 0)
        self.assertEqual(rows[0]["id"], "001")
        self.assertIsNone(rows[0]["favorites"])
        with self.assertRaises(ValueError):
            h.deduplicate([rows[0], dict(rows[0], likes=10)])
        inbox.chmod(0o755)
        with self.assertRaises(ValueError):
            list(h.report_directory(inbox))

    def test_private_card_and_safe_detail(self):
        item = "1" * 19
        url = "https://creator.douyin.com/creator-micro/work-management/work-detail/" + item
        raw = {"status": "已发布", "id": item, "title": "合成案例", "published_at": "2025年03月15日 11:00",
               "_visibility": "私密", "_verified_detail": True, "url": url + "?sample=omit"}
        row = h.normalize(raw, "douyin", "示例", "now")
        self.assertEqual(row["url"], url)
        with self.assertRaises(ValueError):
            h.normalize(dict(raw, id="2" * 19), "douyin", "示例", "now")

    def test_guard_rejects_login_and_wrong_host(self):
        for url in ("https://creator.xiaohongshu.com/login", "https://example.org/"):
            page = mock.Mock(url=url)
            with self.assertRaises(ValueError):
                asyncio.run(h.guard(page, "xiaohongshu"))

    def test_fallback_dedup_does_not_mix_accounts(self):
        data = {"platform": "tencent", "account": "示例", "id": None, "title": "示例作品",
                "published_at": "2025-01-01", "plays": 12}
        self.assertEqual(len(h.deduplicate([data, data.copy(), dict(data, account="另一个示例")])), 2)

    def test_private_card_skips_detail_navigation(self):
        page = mock.Mock(url=h.PAGES["douyin"])
        cards = mock.Mock()
        cards.all = mock.AsyncMock(return_value=[mock.Mock()])
        row = {"title": "合成作品", "published_at": "2025年01月02日 10:20",
               "_visibility": "私密", "plays": "-"}
        with (mock.patch.object(h, "guard", new=mock.AsyncMock()),
              mock.patch.object(h, "load_cards", new=mock.AsyncMock(return_value=cards)),
              mock.patch.object(h, "douyin_card", new=mock.AsyncMock(return_value=row)),
              mock.patch.object(h, "read_detail", new=mock.AsyncMock()) as details):
            source, confirmed = asyncio.run(h.visible_rows(page, "douyin", "示例"))
        details.assert_not_called()
        result = h.normalize(source[0], "douyin", "示例", "now", confirmed)
        self.assertIsNone(result["id"])
        self.assertIsNone(result["url"])
        self.assertIsNone(result["plays"])
