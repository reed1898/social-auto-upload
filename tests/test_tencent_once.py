"""Offline only. No browser, account, media, or network."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sau_cli import build_parser
from sau_commands import tencent
from uploader.tencent_uploader.main import TencentVideo


class OnceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = TencentVideo(
            "sample", "sample.mp4", [], 0, "unused", publish_once=True
        )
        self.page = MagicMock()
        self.field = MagicMock()
        self.field.first = self.field
        self.field.count = AsyncMock(return_value=1)
        self.field.set_input_files = AsyncMock()
        frame = MagicMock()
        frame.locator.return_value = self.field
        self.page.frames = [frame]
        self.page.locator.return_value.count = AsyncMock(return_value=0)
        self.btn = self.page.get_by_role.return_value
        self.btn.click = AsyncMock()
        self.ok = AsyncMock()
        self.ok.is_visible.return_value = False
        self.ai = AsyncMock()
        self.ai.is_visible.return_value = True
        self.page.get_by_text.side_effect = lambda name, **kw: {
            "发表成功": self.ok,
            "含AI生成内容": self.ai,
        }[name]

    async def test_success(self):
        await self.app.upload_video_file(self.page, "sample.mp4")
        await self.app.submit_publish(self.page)
        with self.assertRaises(RuntimeError):
            await self.app.upload_video_file(self.page, "sample.mp4")
        with self.assertRaises(RuntimeError):
            await self.app.submit_publish(self.page)
        self.field.set_input_files.assert_awaited_once()
        self.btn.click.assert_awaited_once()
        self.ok.wait_for.assert_awaited_once()

    async def test_upload_failure(self):
        await self.app.upload_video_file(self.page, "sample.mp4")
        self.page.locator.return_value.count.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "不重传"):
            await self.app.wait_for_upload_complete(self.page)
        self.field.set_input_files.assert_awaited_once()
        self.btn.click.assert_not_awaited()

    async def test_click_failure(self):
        self.btn.click.side_effect = TimeoutError()
        with self.assertRaisesRegex(RuntimeError, "受理不明"):
            await self.app.submit_publish(self.page)
        self.btn.click.assert_awaited_once()
        self.btn.evaluate.assert_not_called()

    async def test_unknown(self):
        self.ok.wait_for.side_effect = TimeoutError()
        with self.assertRaisesRegex(RuntimeError, "受理不明"):
            await self.app.submit_publish(self.page)
        with self.assertRaises(RuntimeError):
            await self.app.submit_publish(self.page)
        self.btn.click.assert_awaited_once()

    async def test_no_ai(self):
        self.ai.is_visible.return_value = False
        with self.assertRaisesRegex(RuntimeError, "AI"):
            await self.app.submit_publish(self.page)
        self.btn.click.assert_not_awaited()

    async def test_cli(self):
        parser = build_parser()
        args = [
            "tencent",
            "upload-video",
            "--account",
            "sample",
            "--file",
            __file__,
            "--title",
            "sample",
        ]
        self.assertFalse(parser.parse_args(args).publish_once)
        with patch.object(tencent, "tencent_setup", new_callable=AsyncMock) as setup:
            with self.assertRaises(ValueError):
                await tencent.run(
                    parser.parse_args(args + ["--publish-once", "--draft"])
                )
            setup.assert_not_awaited()
