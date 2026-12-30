import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock

from sau_commands.single import drafts, matcher, uid_pattern
from uploader.single import AI, OK, RISK, Stop, claim, submit


class Single(unittest.IsolatedAsyncioTestCase):
    def test_uid(self):
        for site, label in [("douyin", "抖音号"), ("xiaohongshu", "小红书账号")]:
            pat = uid_pattern(site, "ABC123")
            self.assertTrue(pat.fullmatch(label + ": ABC123"))
            self.assertFalse(pat.fullmatch(label + ": ABC1234"))

    def test_states(self):
        MATCH = matcher("Example", ["Sample+"])
        self.assertTrue(MATCH.search("sample+"))
        self.assertFalse(MATCH.search("合成样例"))
        for site, mark in [
            ("douyin", "草稿箱(1)"),
            ("xiaohongshu", ""),
            ("xiaohongshu", "草稿箱(1)"),
        ]:
            with self.assertRaises(Stop):
                drafts(site, mark)
        drafts("xiaohongshu", "草稿箱(0)")

    def test_declaration(self):
        self.assertTrue(AI.fullmatch("内容由AI生成"))
        self.assertFalse(AI.fullmatch("来源转载"))
        self.assertTrue(RISK.search("音乐版权受限"))
        self.assertFalse(OK.search("音乐检测未通过"))

    async def test_no_retry(self):
        with TemporaryDirectory() as d:
            lock = claim(Path(d), "test", "hash")
            with self.assertRaises(Stop):
                claim(Path(d), "test", "hash")
            button = AsyncMock()
            button.click.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                await submit(lock, button)
            with self.assertRaises(Stop):
                await submit(lock, button)
            button.click.assert_awaited_once()

    async def test_paragraphs(self):
        from unittest.mock import MagicMock

        from uploader.single import read_body

        body = MagicMock()
        children = body.locator.return_value
        children.count = AsyncMock(return_value=2)
        first, second = AsyncMock(), AsyncMock()
        first.inner_text.return_value = "A → B 🫶"
        second.inner_text.return_value = "#tag"
        children.all = AsyncMock(return_value=[first, second])
        body.inner_text = AsyncMock(return_value="A → B 🫶\n\n#tag")
        self.assertEqual(await read_body(body), "A → B 🫶\n#tag")
        body.inner_text.return_value = "A → B\n#tag"
        self.assertNotEqual(await read_body(body), "A → B 🫶\n#tag")

    async def test_editor(self):
        from patchright.async_api import async_playwright

        from uploader.single import read_body, write_body

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, channel="chromium", chromium_sandbox=True
            )
            try:
                page = await browser.new_page()
                await page.set_content('<div contenteditable="true"><p><br></p></div>')
                box = page.locator("div").first
                text = "甲 → 乙（我）→ 丙 → 丁 🫶\n第二行\nSample\n#测试 #标题"
                for soft in (False, True):
                    await write_body(page, box, text, soft)
                    self.assertEqual(await read_body(box), text)
                await page.set_content(
                    "<div><p>甲&nbsp;→ 乙（我）→ <b>丙</b> → 丁 🫶</p><p>第二行</p><p>Sample</p><p><span>#测试</span> #标题</p></div>"
                )
                self.assertEqual(await read_body(box), text)
            finally:
                await browser.close()

    def test_recovery(self):
        digest = "a" * 64
        with TemporaryDirectory() as d:
            original = claim(Path(d), "xiaohongshu", digest)
            with self.assertRaises(Stop):
                claim(Path(d), "xiaohongshu", digest, True)
            original.write_text("reserved\npre-submit failure\n")
            second = claim(Path(d), "xiaohongshu", digest, True)
            self.assertEqual(original.read_text(), "reserved\npre-submit failure\n")
            self.assertEqual(second.with_suffix(".sent"), original.with_suffix(".sent"))
            with self.assertRaises(Stop):
                claim(Path(d), "xiaohongshu", digest, True)

    def test_manifest(self):
        import hashlib
        import json
        from types import SimpleNamespace

        from sau_commands.single import inputs

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = SimpleNamespace(
                brief=root / "brief.json",
                session=root / "state",
                site="douyin",
                recover_editor=False,
            )
            a.session.write_text("{}")
            a.session.chmod(0o600)
            (root / "clip").write_bytes(b"sample")
            (root / "cover").touch()
            data = {
                "site": a.site,
                "name": "Example",
                "uid": "sample",
                "video": "clip",
                "cover": "cover",
                "title": "Example",
                "body": "Sample line",
                "required_text": "line",
                "sha256": hashlib.sha256(b"sample").hexdigest(),
                "keywords": ["Example"],
                "expected_count": 2,
                "ai_generated": True,
            }
            a.brief.write_text(json.dumps(data))
            inputs(a)
            for key, value in (
                ("site", "other"),
                ("required_text", "missing"),
                ("sha256", "wrong"),
                ("ai_generated", False),
            ):
                a.brief.write_text(json.dumps({**data, key: value}))
                with self.assertRaises(Stop):
                    inputs(a)
