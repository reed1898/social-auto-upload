"""Single approved video, isolated context. No legacy upload loop."""

import hashlib
import json
import re
from pathlib import Path

from uploader.single import Stop, claim, normalize, prepare, require, submit, transfer

from .history import PAGES, detail_link, guard, verify_identity

HOME = {
    "douyin": "https://creator.douyin.com/creator-micro/home",
    "xiaohongshu": "https://creator.xiaohongshu.com/new/home",
}
UPLOAD = {
    "douyin": "https://creator.douyin.com/creator-micro/content/upload",
    "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish?from=homepage&target=video",
}


def register(parsers):
    p = parsers.add_parser("single", help="Check one AI video, optionally publish once")
    p.add_argument("site", choices=HOME)
    p.add_argument("--brief", type=Path, required=True, help="Local JSON manifest")
    p.add_argument("--session", type=Path, required=True, help="Private storage state")
    p.add_argument(
        "--recover-editor",
        action="store_true",
        help="One recovery after recorded pre-submit failure",
    )
    p.add_argument(
        "--publish-once",
        action="store_true",
        help="Enable immediate upload and submission",
    )


def matcher(title, keywords):
    require(
        isinstance(keywords, list)
        and keywords
        and all(isinstance(k, str) and k.strip() for k in keywords),
        "缺少查重关键词",
    )
    return re.compile("|".join(map(re.escape, [title, *keywords])), re.IGNORECASE)


def inputs(a):
    data = json.loads(a.brief.read_text(encoding="utf-8"))
    require(data["site"] == a.site and data["ai_generated"] is True, "平台或声明不符")
    a.name, a.uid = data["name"], data["uid"]
    a.title, a.body = data["title"], data["body"]
    a.required = data["required_text"]
    require(
        all(
            isinstance(v, str) and v.strip()
            for v in (a.name, a.uid, a.title, a.body, a.required)
        )
        and a.required in a.body
        and normalize(a.body) == a.body,
        "账号、标题或正文不符",
    )
    a.match = matcher(a.title, data["keywords"])
    a.expected = data["expected_count"]
    require(type(a.expected) is int and a.expected > 0, "需要已有作品数")
    a.video = a.brief.parent / data["video"]
    a.cover = a.brief.parent / data["cover"]
    a.sha = data["sha256"]
    require(
        a.cover.is_file() and hashlib.sha256(a.video.read_bytes()).hexdigest() == a.sha,
        "素材校验失败",
    )
    require(
        a.session.is_file() and not a.session.stat().st_mode & 0o077, "登录文件权限异常"
    )
    require(not a.recover_editor or a.publish_once, "恢复需显式允许发布")


async def visit(p, a, url):
    a.stage = "打开" + ("主页" if url == HOME[a.site] else "管理页")
    await p.goto(url, wait_until="domcontentloaded", timeout=40000)
    await p.wait_for_timeout(2700)
    await guard(p, a.site)


def uid_pattern(site, uid):
    label = "抖音号" if site == "douyin" else "(?:小红书号|小红书账号)"
    return re.compile(r"^\s*" + label + r"\s*[:：]?\s*" + re.escape(uid) + r"\s*$")


async def identity(p, a):
    await visit(p, a, HOME[a.site])
    a.stage = "核验主页昵称"
    await verify_identity(p, a.name)
    dy = a.site == "douyin"
    trigger = p.locator(
        'button[class*="account-trigger-"]:visible'
        if dy
        else ".user-info .name-box:visible"
    )
    for attempt in range(2):
        if attempt and await trigger.count() == 1:
            await trigger.hover()
            await p.wait_for_timeout(1000)
        await guard(p, a.site)
        if await p.get_by_text(uid_pattern(a.site, a.uid)).first.is_visible():
            print("账号昵称、唯一号精确匹配", flush=True)
            return
    label = "抖音号" if dy else "(?:小红书号|小红书账号)"
    print(
        "昵称通过，唯一号标签可见",
        await p.get_by_text(re.compile(label)).first.is_visible(),
        "独立值匹配",
        await p.get_by_text(a.uid, exact=True).first.is_visible(),
        "入口",
        await trigger.count(),
    )
    raise Stop("无法核实唯一号")


async def scan(p, a):
    await visit(p, a, PAGES[a.site])
    a.stage = "核对单片"
    dy = a.site == "douyin"
    cards = p.locator(
        '[class*="creator-work-card-"]:visible' if dy else ".note-card:visible"
    )
    await cards.first.wait_for(timeout=15000)
    await guard(p, a.site)
    total = p.get_by_text(re.compile(r"^作品\s*\(\d+\)$" if dy else r"^全部\s*\d+$"))
    n = (
        int(re.search(r"\d+", await total.inner_text())[0])
        if await total.count() == 1
        else None
    )
    for _ in range(5):
        before = await cards.count()
        if n is None or before >= n:
            break
        await cards.last.scroll_into_view_if_needed()
        await cards.last.hover()
        await p.mouse.wheel(0, 850)
        await p.wait_for_timeout(1700)
        await guard(p, a.site)
        if before == await cards.count():
            break
    pending = await cards.filter(
        has_text=re.compile(
            "审核中|待审核|发布中|上传中|定时|待发布|草稿|发送中|处理中|预约"
        )
    ).count()
    print("在审或在途卡片", pending)
    loaded = await cards.count()
    hits = cards.filter(has_text=a.match)
    print(
        "总数",
        n,
        "近期可见",
        await cards.count(),
        "目标候选",
        await hits.count(),
        flush=True,
    )
    if await hits.count():
        require(await hits.count() == 1, "同片候选不唯一")
        await receipt(p, a, hits)
        return False
    require(n == loaded == a.expected and not pending, "作品基数、加载或在途异常")
    if not dy:
        tab = p.locator(".notes-container .tab-item").filter(
            has_text=re.compile("^审核中$")
        )
        await tab.click()
        await (
            p.locator(".tab-item--active")
            .filter(has_text=re.compile("^审核中$"))
            .wait_for()
        )
        await p.wait_for_timeout(3000)
        await guard(p, a.site)
        empty = await p.locator(
            '[class*="empty"]:visible,[class*="no-data"]:visible'
        ).count()
        print("审核中卡片", await cards.count(), "空列表标记", empty, flush=True)
        box = p.locator(".notes-container:visible")
        require(
            await cards.count() == 0 and await box.count() == 1, "审核列表非空或未核实"
        )
        await p.wait_for_timeout(2100)
        require(await cards.count() == 0, "审核中有记录")
        lines = (await box.inner_text()).splitlines()
        require(
            "没有找到相关笔记" in lines
            or any(
                re.fullmatch(r"(?:暂无|还没有|没有)(?:笔记|数据|内容|作品)", line)
                for line in lines
            ),
            "在审状态不明",
        )
    return True


async def receipt(p, a, card):
    dy = a.site == "douyin"
    title = card.locator('[class*="__title-"]' if dy else ".note-card__title")
    require(
        a.title in await title.inner_text() or a.required in await title.inner_text(),
        "疑似同片，状态待核",
    )
    status = card.get_by_text(
        re.compile("审核中|待审核|待发布|已发布|发布中|未通过|草稿|定时发布")
    )
    print(
        "同片命中",
        "指定文本可见" if a.required in await card.inner_text() else "正文尚未核实",
    )
    for anchor in await card.locator("a[href]:visible").all():
        url = (await anchor.get_attribute("href") or "").split("?")[0]
        if re.fullmatch(
            r"https://www\.douyin\.com/video/\d{15,22}"
            if dy
            else r"https://www\.xiaohongshu\.com/explore/[a-f0-9]{24}",
            url,
        ):
            print("可见作品链接", url)
    if await status.count():
        print(
            "状态",
            re.search(
                "审核中|待审核|待发布|已发布|发布中|未通过|草稿|定时发布",
                await status.first.inner_text(),
            )[0],
        )
        if (await status.first.inner_text()).strip() != "已发布":
            return
    if not dy:
        await (
            p.locator(".notes-container .tab-item")
            .filter(has_text=re.compile("^已发布$"))
            .click()
        )
        await (
            p.locator(".tab-item--active")
            .filter(has_text=re.compile("^已发布$"))
            .wait_for()
        )
        await p.wait_for_timeout(2300)
        await guard(p, a.site)
        require(
            await card.count() == 1 and a.title == (await title.inner_text()).strip(),
            "已发布标签未确认",
        )
        print("已发布页签唯一命中")
    else:
        stamp = await card.locator('[class*="__publish-"]').inner_text()
        print(
            "发布栏",
            re.sub(r"[^0-9年月日时分刚刚前昨天今发布公开私密可见好友 :.-]", "", stamp)[
                :40
            ],
        )
    target = title if dy else card.locator(".note-card__action-btn").nth(2)
    if not dy:
        await target.hover()
        await p.get_by_text("查看数据", exact=True).first.wait_for()
    async with p.context.expect_page() as popup:
        await target.click()
    detail = await popup.value
    await detail.wait_for_load_state("domcontentloaded")
    await guard(detail, a.site)
    link = detail_link(a.site, detail.url)
    require(link, "回执地址不明")
    await detail.get_by_text(
        re.compile(re.escape(a.title) + "|" + re.escape(a.required))
    ).first.wait_for(timeout=16000)
    print(
        "匹配详情",
        *link,
        "完整正文可见",
        await detail.get_by_text(a.body, exact=False).first.is_visible(),
    )


def drafts(site, mark):
    if site == "douyin" and not mark:
        return
    require(re.fullmatch(r"草稿箱\s*[（(]0[）)]", mark), "草稿冲突或状态不可见")


async def execute(a, p):
    await identity(p, a)
    if not await scan(p, a):
        return
    await visit(p, a, UPLOAD[a.site])
    a.stage = "独立上传入口草稿核查"
    t = p.get_by_text(re.compile(r"^草稿箱\s*[（(]\d+[）)]$"))
    mark = await t.inner_text() if await t.count() == 1 and await t.is_visible() else ""
    print("可见草稿", mark or "无计数", flush=True)
    drafts(a.site, mark)
    if not mark:
        require(
            not await p.get_by_text(
                re.compile("草稿|恢复编辑|继续编辑|正在上传|定时中")
            ).first.is_visible(),
            "可见草稿或在途需核实",
        )
    if not a.publish_once:
        return
    if a.site == "xiaohongshu":
        await verify_identity(p, a.name)
    await guard(p, a.site)
    require(
        await p.locator(
            "input.upload-btn-input, input.upload-input, input[type=file][accept*=video]"
            if a.site == "douyin"
            else "input.upload-input"
        ).count()
        == 1,
        "上传入口不唯一",
    )
    require(hashlib.sha256(a.video.read_bytes()).hexdigest() == a.sha, "原片变化")
    record = claim(
        Path.home() / ".local/share/sau-single", a.site, a.sha, a.recover_editor
    )
    print("已锁定本片单次传输", flush=True)
    try:
        await transfer(p, a)
        button = await prepare(p, a)
    except Exception:
        with record.open("a") as f:
            f.write("pre-submit failure\n")
        raise
    a.stage = "单次提交后受理不明，不重试"
    print("单次提交，禁止重试", flush=True)
    await submit(record, button)
    await p.wait_for_timeout(5000)
    await guard(p, a.site)
    print(
        "受理提示",
        await p.get_by_text(re.compile("发布成功|提交成功|审核中")).first.is_visible(),
        flush=True,
    )
    result = await p.context.new_page()
    await identity(result, a)
    require(not await scan(result, a), "未确认受理")


async def run(a):
    from patchright.async_api import async_playwright

    a.stage = "本机文件"
    try:
        inputs(a)
        a.stage = "隔离会话"
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, channel="chromium", chromium_sandbox=True
            )
            try:
                ctx = await browser.new_context(
                    storage_state=str(a.session), accept_downloads=False
                )
                ctx.set_default_timeout(9000)
                await execute(a, await ctx.new_page())
            finally:
                await browser.close()
        return 0
    except Exception as e:  # noqa: BLE001 - redact private browser errors at CLI boundary
        print("停止", a.stage, str(e) if isinstance(e, Stop) else type(e).__name__)
        return 2
