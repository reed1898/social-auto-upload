"""Strict mode shared by the two SAU video adapters."""

import os
import re


class Stop(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def claim(directory, site, digest, recover=False):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        not directory.is_symlink() and not directory.stat().st_mode & 0o077,
        "记录目录权限异常",
    )
    path = directory / (site + "-" + digest)
    require(not path.with_suffix(".sent").exists(), "本机已有发布尝试")
    if recover:
        require(
            path.is_file()
            and not path.is_symlink()
            and path.read_text() == "reserved\npre-submit failure\n",
            "未确认发布前失败",
        )
        path = path.with_suffix(".recovery")
    try:
        with path.open("x") as f:
            f.write(
                "reserved after recorded failure before submit\n"
                if recover
                else "reserved\n"
            )
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        raise Stop("已有本机尝试记录，不重传")
    return path


async def submit(path, button):
    marker = path.with_suffix(".sent")
    try:
        with marker.open("x") as f:
            f.write("acceptance unknown\n")
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        raise Stop("已尝试提交，禁止重复")
    await button.click(timeout=6000)


AI = re.compile(
    r"^(?:内容由AI生成|AI生成|含AI生成内容|内容含AI生成|包含AI生成内容|AI生成内容|笔记含AI合成内容|含有AI生成内容|内容含AI合成|含AI生成|AI辅助创作|含AI合成内容|内容由AI生成或合成|AI合成|内容含AI生成信息)$"
)
RISK = re.compile(
    "版权受限|版权风险|音乐不可用|音乐侵权|无权使用|需授权|未获授权|无版权|静音处理|消音|将被静音|禁止发布|上传失败|审核失败|检测中|转码中|存在风险|不可发布|使用受限"
)
OK = re.compile(
    "音乐版权检测通过|音乐检测通过|音乐可用|音乐版权无异常|未发现音乐版权问题|音乐版权正常|音频检测通过"
)


def normalize(text):
    return (
        re.sub(
            r"\n+",
            "\n",
            text.replace("\xa0", " ")
            .replace("\u200b", "")
            .replace("\ufeff", "")
            .replace("\r", ""),
        )
        .strip("\n")
        .rstrip(" ")
    )


async def read_body(body):
    return normalize(await body.inner_text())


async def write_body(page, body, text, soft=False):
    await body.click()
    if await read_body(body):
        await body.press("ControlOrMeta+a")
        await body.press("Backspace")
        require(not await read_body(body), "编辑器清空失败")
    for i, line in enumerate(text.split("\n")):
        if i:
            await page.keyboard.press("Escape")
            await page.keyboard.press("Shift+Enter" if soft else "Enter")
        await page.keyboard.insert_text(line)
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(900)


async def transfer(page, a):
    a.stage = "单次选择原片"
    selector = (
        "input.upload-btn-input, input.upload-input, input[type=file][accept*=video]"
        if a.site == "douyin"
        else "input.upload-input"
    )
    await page.locator(selector).set_input_files(str(a.video))
    print("原片已交给上传控件", flush=True)


async def validate(page, a, title, body):
    from sau_commands.history import guard

    await guard(page, a.site)
    require(
        await title.input_value() == a.title and await read_body(body) == a.body,
        "标题或正文回读不一致",
    )
    require(
        await page.get_by_text(AI).locator("visible=true").count() == 1, "AI声明未确认"
    )
    require(
        not await page.locator(
            "[role=dialog]:visible,.d-modal:visible,.semi-modal:visible"
        ).count(),
        "确认框未关闭",
    )
    require(
        not await page.get_by_text(RISK).first.is_visible(), "版权、处理或上传状态异常"
    )
    selected = page.locator(
        "label:has(input:checked),[aria-checked=true],.semi-switch-checked"
    ).filter(has_text=re.compile("原创|独家|独占|同步|定时"))
    require(not await selected.count(), "原创、独占或发布范围冲突")
    music = page.get_by_text(
        re.compile(
            "版权|音乐|音频|音轨|消音|静音|配乐|未授权|侵权|需授权|授权证明|音源|音效|歌曲|原声"
        )
    )
    flags = [el for el in await music.all() if await el.is_visible()]
    require(
        not await page.locator('[role="alert"]:visible,.d-toast:visible').count(),
        "有待核提示",
    )
    flags = [
        el
        for el in flags
        if (await el.inner_text()).strip() not in ("添加音乐", "选择音乐")
    ]
    if flags:
        require(
            all([OK.search(await el.inner_text()) for el in flags]),
            "音乐检查提示需确认",
        )
    else:
        print("无独立音频检查或版权警告，保留原片，未获单独音乐许可凭据")
    btn = page.get_by_role("button", name="发布", exact=True)
    require(await btn.count() == 1 and await btn.is_enabled(), "无唯一可用发布按钮")
    require(
        await page.get_by_text("公开可见", exact=True).first.is_visible()
        or a.site == "douyin",
        "非公开",
    )
    require(
        not await page.get_by_text(re.compile("独家|同步到|定时发布|原创声明"))
        .locator("..")
        .locator("input:checked,[aria-checked=true],.d-switch-checked")
        .count(),
        "额外选项已勾选",
    )


async def prepare(page, a):
    dy = a.site == "douyin"
    if dy:
        from uploader.douyin_uploader.main import DouYinVideo

        adapter = DouYinVideo(
            a.title,
            str(a.video),
            [],
            0,
            str(a.session),
            thumbnail_portrait_path=str(a.cover),
            desc=a.body,
            declaration="内容由AI生成",
        )
        title = page.locator('input[placeholder*="填写作品标题"]')
        body = page.locator('div.zone-container[contenteditable="true"]')
    else:
        from uploader.xiaohongshu_uploader.main import XiaoHongShuVideo

        adapter = XiaoHongShuVideo(
            a.title,
            str(a.video),
            [],
            0,
            str(a.session),
            thumbnail_path=str(a.cover),
            desc=a.body,
        )
        title = page.locator('input[placeholder*="填写标题"]')
        body = page.locator(
            '[contenteditable=true]:has(p[data-placeholder*="正文"]),.tiptap[contenteditable=true]'
        )
    a.stage = "单次传输后等待编辑表单"

    await title.wait_for(timeout=60000)
    from sau_commands.history import guard

    await guard(page, a.site)
    if not dy:
        await page.get_by_text(
            re.compile("上传成功|重新上传|编辑封面|已上传|上传失败|版权受限")
        ).first.wait_for(timeout=30000)
    await page.wait_for_timeout(2500)

    print("表单可见，正文编辑器", await body.count(), flush=True)
    require(not await page.get_by_text(RISK).first.is_visible(), "上传或版权检查未通过")
    a.stage = "核对标题和正文"
    if await title.input_value() != adapter.title:
        await title.fill(adapter.title)
    if await read_body(body) != a.body:
        require(not await read_body(body), "存在旧正文")
        await write_body(page, body, a.body)
        if await read_body(body) != a.body:
            await write_body(page, body, a.body, True)
    actual = await read_body(body)
    print("指定文本匹配", a.required in actual)
    if actual != a.body:
        print(
            "实际长度",
            len(actual),
            "预期",
            len(a.body),
            "行长度",
            list(map(len, actual.splitlines())),
            flush=True,
        )
    require(actual == a.body, "正文回读不一致")
    await cover(page, a, adapter, dy)
    await declare(page, a, dy)
    a.stage = "声明、原声和文案复核"
    await validate(page, a, title, body)
    print("正文、标题及AI标注已核验，未发现音乐限制提示")
    return page.get_by_role("button", name="发布", exact=True)


async def cover(page, a, adapter, dy):
    a.stage = "单次设置封面"
    if (
        dy
        and getattr(a, "image_sent", False)
        and not await page.locator("div.dy-creator-content-modal:visible").count()
        and await page.get_by_text("编辑封面", exact=True).first.is_visible()
    ):
        return
    if dy:
        if not await page.locator("div.dy-creator-content-modal:visible").count():
            tip = page.get_by_text("我知道了", exact=True)
            if (
                await tip.count() == 1
                and await tip.is_visible()
                and await page.get_by_text("横/竖双封面缺失", exact=True).is_visible()
            ):
                await tip.click()
            a.stage = "选择竖封面"
            if await page.locator('[class*="publish-mention-wrapper"]:visible').count():
                editor = page.locator('div.zone-container[contenteditable="true"]')
                await editor.focus()
                await editor.press("ControlOrMeta+End")
                await page.keyboard.press("Space")
                await page.wait_for_timeout(400)
                await page.keyboard.press("Escape")
            await page.locator('input[placeholder*="填写作品标题"]').click()
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(700)
            control = page.locator('[class*="coverControl-"]:visible').first
            await control.click(timeout=3500)
        a.stage = "竖封面上传"
        modal = page.locator("div.dy-creator-content-modal:visible")
        if not getattr(a, "image_sent", False):
            await modal.locator(
                ".semi-upload:has(.semi-upload-drag-area-main-text) input.semi-upload-hidden-input"
            ).first.set_input_files(adapter.thumbnail_portrait_path)
            a.image_sent = True
        await page.wait_for_timeout(3000)
        a.stage = "竖封面完成"
        await modal.get_by_role("button", name="完成", exact=True).first.click()
        skip = page.get_by_text("暂不设置", exact=True)
        await page.wait_for_timeout(800)
        if (
            await skip.is_visible()
            and await page.get_by_text("设置横封面", exact=True).first.is_visible()
        ):
            await skip.click()
    else:
        tip = page.get_by_text("我知道了", exact=True)
        if (
            await tip.count() == 1
            and await tip.is_visible()
            and await page.get_by_text(
                "视频可以PK封面啦，快来试试吧", exact=True
            ).is_visible()
        ):
            await tip.click()
        a.stage = "打开封面选择"
        if not await page.get_by_text("上传封面", exact=True).first.is_visible():
            await page.locator(".cover-plugin-preview .default").first.hover()
            await page.get_by_text("编辑封面", exact=True).first.click()
        await page.wait_for_timeout(1000)
        if await page.get_by_text("生成封面", exact=True).first.is_visible():
            if not getattr(a, "image_sent", False):
                await page.locator(
                    ".upload-btn input[type=file][accept*=image]"
                ).set_input_files(adapter.thumbnail_path)
                a.image_sent = True
                await page.wait_for_timeout(3500)
            await page.get_by_text("完成", exact=True).click()
            await page.get_by_text("生成封面", exact=True).first.wait_for(
                state="hidden"
            )
            print("封面完成")
            return
        a.stage = "上传封面选项"
        await page.get_by_text("上传封面", exact=True).click()
        a.stage = "封面文件"
        await page.locator(
            'div.upload-wrapper input[type="file"][accept*="image"]'
        ).set_input_files(adapter.thumbnail_path)
        await page.wait_for_timeout(4000)
        a.stage = "确认封面"
        modal = page.locator("div.d-modal:visible")
        await modal.locator(".d-modal-footer").get_by_text("确定", exact=True).click()
    await modal.first.wait_for(state="hidden")


async def declare(page, a, dy):
    a.stage = "AI声明"
    entry = re.compile(
        "^(请选择自主声明|添加自主声明|请选择声明类型)$" if dy else "^添加内容类型声明$"
    )
    if not await page.get_by_text(AI).first.is_visible():
        await page.get_by_text(entry).first.click()
    await page.wait_for_timeout(800)
    print("AI选项", await page.get_by_text(AI).count(), flush=True)
    if dy:
        modal = page.locator(".semi-modal-content:visible").filter(
            has_text="请选择声明类型"
        )
        option = modal.locator("label.semi-radio").filter(has_text="内容由AI生成")
        a.stage = "AI单选"
        await option.click(timeout=3500)
        a.stage = "AI确定"
        await (
            modal.locator("button.semi-button-primary")
            .filter(has_text="确定")
            .click(timeout=3500)
        )
        await modal.wait_for(state="hidden")
        await page.wait_for_timeout(800)
        return
    await page.get_by_text(AI).filter(visible=True).first.click()
    await page.wait_for_timeout(700)
    confirm = page.get_by_role("button", name=re.compile("^(确定|确认)$"))
    if await confirm.count():
        await confirm.filter(visible=True).last.click()
    await page.wait_for_timeout(2000)
