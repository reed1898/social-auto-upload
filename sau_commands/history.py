"""Read only published creator history. Never call upload operations."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

PAGES = {
    "douyin": "https://creator.douyin.com/creator-micro/content/manage",
    "xiaohongshu": "https://creator.xiaohongshu.com/new/note-manager",
    "tencent": None,  # Offline report only.
}
ALIASES = {
    "id": "作品ID 视频ID 笔记ID 动态ID",
    "title": "标题 作品标题 作品名称 视频标题 笔记标题 视频描述",
    "published_at": "发布时间 发表时间 作品发布时间 笔记发布时间",
    "url": "链接 作品链接 笔记链接 视频链接",
    "plays": "播放 播放量 播放次数",
    "reads": "阅读 阅读量 阅读次数 观看量 观看次数",
    "likes": "赞 点赞 点赞量 点赞数 点赞次数",
    "comments": "评论 评论量 评论数 评论次数",
    "favorites": "收藏 收藏量 收藏数 收藏次数",
    "shares": "分享 分享量 分享数 转发 转发量 分享次数",
    "status": "状态 作品状态 笔记状态 发布状态",
    "account": "账号 账号名称",
    "platform": "平台",
}
METRICS = ("plays", "reads", "likes", "comments", "favorites", "shares")


def count(value):
    text = str(value).strip()
    if "," in text and not re.fullmatch(r"\d{1,3}(,\d{3})+", text):
        return None
    text = text.replace(",", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(万|亿)?", text)
    if not match:
        return None
    n = Decimal(match[1]) * {None: 1, "万": 10000, "亿": 100000000}[match[2]]
    return int(n) if n == int(n) else None

LABELS = {"douyin": "抖音", "xiaohongshu": "小红书", "tencent": "视频号"}
LINKS = {
    "douyin": r"https://(?:www\.)?douyin\.com/(?:video|note)/([0-9]+)",
    "xiaohongshu": r"https://(?:www\.)?xiaohongshu\.com/(?:explore|discovery/item)/([a-zA-Z0-9]+)",
    "tencent": r"https://channels\.weixin\.qq\.com/(?:web/pages/feed|feed)/([a-zA-Z0-9_-]+)",
}
PUBLISHED = {"已发布", "已发表", "发布成功", "已公开", "published"}
KEYS = {word.lower(): key for key, words in ALIASES.items()
        for word in [key, *words.split()]}


def text(value):
    return "" if value is None else str(value).strip()


def canonical(labels):
    keys = [KEYS.get(re.sub(r"\s+", "", text(v)).lower()) for v in labels]
    known = [key for key in keys if key]
    if len(known) != len(set(known)):
        raise ValueError("表头重名或指标含义冲突，请只保留一列同类指标")
    return keys


def records(rows):
    for index, labels in enumerate(rows):
        if index > 20:
            break
        keys = canonical(labels)
        if {"title", "id", "url"}.intersection(keys) and "published_at" in keys:
            for row in rows:
                if any(text(v) for v in row):
                    yield {k: v for k, v in zip(keys, row) if k}
            return
    raise ValueError("未找到发布时间及标题、作品ID、链接中的至少一项")


def report(path):
    if path.suffix.lower() == ".xlsx":
        import defusedxml  # fail closed if optional XML protection is missing
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            yield from records(book.active.values)
        finally:
            book.close()
    elif path.suffix.lower() in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield from records(csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ","))
    else:
        raise ValueError("只支持 UTF-8 CSV、TSV 或 XLSX")


def normalize(raw, site, account, collected, published_only=False):
    if text(raw.get("account")) not in ("", account):
        return None
    if text(raw.get("platform")) not in ("", site, LABELS[site]):
        return None
    status = text(raw.get("status")).lower()
    if status not in PUBLISHED and (status or not published_only):
        return None
    published = text(raw.get("published_at"))
    date = re.fullmatch(r"(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?"
                        r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?", published)
    if not date:
        return None
    zone = ZoneInfo("Asia/Shanghai")
    try:
        when = datetime(*(int(v or 0) for v in date.groups()), tzinfo=zone)
    except ValueError:
        return None
    if when > datetime.now(zone):
        return None
    raw_id = raw.get("id")
    item_id = text(raw_id)
    if isinstance(raw_id, float) or (isinstance(raw_id, int) and len(item_id) > 15):
        item_id = ""
    if not re.fullmatch(r"[\w-]+", item_id):
        item_id = ""
    link = re.split(r"[?#]", text(raw.get("url")))[0].rstrip("/")
    match = re.fullmatch(LINKS[site], link)
    if not match or (item_id and item_id != match[1]):
        link = ""
    else:
        item_id = match[1]
    title = text(raw.get("title"))
    if not (item_id or title):
        return None
    return dict(platform=site, account=account, id=item_id or None, title=title or None,
                published_at=published, url=link or None,
                **{k: count(raw.get(k)) for k in METRICS}, collected_at=collected)


def register(parsers):
    parser = parsers.add_parser("history", help="只读查询已发布作品及可见指标")
    parser.add_argument("site", choices=PAGES)
    parser.add_argument("--account", required=True, help="本人后台显示的账号名")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--report", type=Path, help="本人后台导出的报表")
    source.add_argument("--session", type=Path, help="本机 SAU 会话文件，仅限已授权账号")
    parser.add_argument("--published-only", action="store_true", help="确认无状态列的报表仅含已发布作品")
    parser.add_argument("--id")
    parser.add_argument("--title", help="标题包含的文字")
    parser.add_argument("--format", choices=("json", "csv"), default="json")


async def verify_identity(page, account):
    identity = page.locator(
        'header, [role="banner"], [class*="user-name"], [class*="account-name"], '
        '[class*="userName"], [class*="nickname"], [class*="user-info"], '
        'button[class*="account-trigger-"]')
    await identity.get_by_text(account, exact=True).first.wait_for(timeout=12000)
    for area in await identity.all():
        if await area.is_visible() and account in (await area.inner_text()).splitlines():
            return
    raise ValueError("无法从可见账号栏核实本人账号，停止读取")


async def visible_rows(page, site, account):
    """Read rendered creator cards only. No network interception."""
    expected = urlsplit(PAGES[site])
    current = urlsplit(page.url)
    if (current.scheme, current.netloc, current.path.rstrip("/")) != (
            "https", expected.netloc, expected.path):
        raise ValueError("未到达预期管理页，需核实登录和页面路径")
    if site == "douyin":
        # Management omits the account name. live() verifies it on the home page.
        cards = page.locator('[class*="creator-work-card-"]:visible')
        await cards.first.wait_for(timeout=15000)
        result = []
        for card in await cards.all():
            title = card.locator('[class*="__title-"]:visible')
            published = card.locator('[class*="__publish-"]:visible')
            if await title.count() != 1 or await published.count() != 1:
                continue
            stamp = (await published.inner_text()).strip()
            try:
                when = datetime.strptime(stamp, "%Y年%m月%d日 %H:%M")
            except ValueError:
                continue
            if when > datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None):
                continue
            if re.search(r"^(审核中|未发布|定时发布|草稿|已删除|未通过|发布失败|已下架|仅自己可见)$",
                         await card.inner_text(), re.M):
                continue
            row = {"title": await title.inner_text(), "published_at": stamp}
            for metric in await card.locator('[class*="metric-item-container-"]:visible').all():
                label = metric.locator('[class*="metric-label-"]:visible')
                value = metric.locator('[class*="metric-value-"]:visible')
                if await label.count() == 1 and await value.count() == 1:
                    key = KEYS.get((await label.inner_text()).strip())
                    if key in METRICS:
                        row[key] = await value.inner_text()
            if count(row.get("plays")) is not None:
                row["status"] = "已发布"
                result.append(row)
        return result, False
    await verify_identity(page, account)
    if site == "xiaohongshu":
        # Only the published filter is used. No per-post buttons or detail links.
        tab = page.locator(".notes-container .tab-item").filter(has_text=re.compile("^已发布$"))
        await tab.click(timeout=8000)
        await page.locator(".tab-item--active").filter(has_text=re.compile("^已发布$")).wait_for(timeout=8000)
        # Background telemetry can keep the network active after the filter has settled.
        await page.locator(".notes-container [aria-busy=true], .notes-container .loading:visible").first.wait_for(
            state="hidden", timeout=12000)
        cards = page.locator(".note-card:visible")
        await cards.first.wait_for(timeout=12000)
        # The visible icons have no text labels. Unknown designs remain missing.
        icons = {"6dea39a3066198df": "reads", "c314fd37ee2273df": "comments",
                 "458830fd364727b8": "likes", "6d1a511b8ff35cc2": "favorites",
                 "2c6b226ac8247f2f": "shares"}
        result = []
        for card in await cards.all():
            title = card.locator(".note-card__title:visible")
            stamp = card.locator(".note-card__time:visible")
            if await title.count() != 1 or await stamp.count() != 1:
                continue
            row = {"title": await title.inner_text(), "published_at": await stamp.inner_text(),
                   "status": "已发布"}
            for stat in await card.locator(".note-card__stat:visible").all():
                icon = stat.locator("svg path")
                if await icon.count() == 1:
                    shape = await icon.get_attribute("d") or ""
                    key = icons.get(hashlib.sha256(shape.encode()).hexdigest()[:16])
                    if key:
                        row[key] = await stat.inner_text()
            result.append(row)
        return result, False
    raise ValueError("该平台只支持报表导入")


async def live(site, account, session):
    if not PAGES[site]:
        raise ValueError("视频号仅支持 --report，请使用本人导出的报表")
    from patchright.async_api import async_playwright
    if (session.is_symlink() or not session.is_file() or session.stat().st_uid != os.getuid()
            or session.stat().st_mode & 0o077 or session.name.split("_")[0] != site
            or session.suffix != ".json"):
        raise ValueError("请指定本人私有的对应平台 SAU 会话文件")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, channel="chromium", chromium_sandbox=True)
        try:
            ctx = await browser.new_context(storage_state=session, accept_downloads=False)
            page = await ctx.new_page()
            if site == "douyin":
                await page.goto("https://creator.douyin.com/creator-micro/home",
                                wait_until="domcontentloaded", timeout=45000)
                await verify_identity(page, account)
                if urlsplit(page.url).netloc != "creator.douyin.com":
                    raise ValueError("账号验证异常")
            await page.goto(PAGES[site], wait_until="domcontentloaded", timeout=45000)
            await page.locator('table:visible, article:visible, [role=table]:visible, '
                               '[class*="item"]:visible, [class*="card"]:visible').first.wait_for(timeout=15000)
            return await visible_rows(page, site, account)
        except Exception:
            raise ValueError("本人账号、登录或可见结构未核验，请改用官方报表") from None
        finally:
            await browser.close()


def export(rows, fmt):
    directory = Path.home() / ".local" / "share" / "sau-history"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (directory.is_symlink() or directory.stat().st_mode & 0o077 or
            directory.stat().st_uid != os.getuid() or
            any((p / ".git").exists() for p in [directory, *directory.resolve().parents])):
        raise ValueError("导出目录必须私有且位于 Git 工作树外")
    path = directory / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ.") + fmt)
    with os.fdopen(os.open(path, os.O_EXCL | os.O_WRONLY | os.O_CREAT, 0o600),
                   "w", encoding="utf-8-sig" if fmt == "csv" else "utf-8", newline="") as f:
        if fmt == "json":
            json.dump(rows, f, ensure_ascii=False, indent=2)
        else:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow({k: "'" + v if isinstance(v, str) and
                                 v.lstrip().startswith(("=", "+", "-", "@")) else v
                                 for k, v in row.items()})
    return path


async def run(args):
    if not args.account.strip():
        raise ValueError("账号不能为空")
    if args.session:
        if args.published_only:
            raise ValueError("--published-only 仅用于无状态报表")
        source, confirmed = await live(args.site, args.account, args.session)
    else:
        source, confirmed = report(args.report), args.published_only
    collected = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    excluded = 0
    for raw in source:
        item = normalize(raw, args.site, args.account, collected, confirmed)
        if item is None:
            excluded += 1
            continue
        if args.id and item["id"] != args.id:
            continue
        if args.title and args.title not in (item["title"] or ""):
            continue
        item["source"] = "visible_page" if args.session else "report"
        rows.append(item)
    if not rows:
        raise ValueError("没有可确认的匹配作品，请核对状态、账号、筛选条件或报表列名")
    path = export(rows, args.format)
    scope = "当前可见页" if args.session else "导入报表"
    print(f"{scope}，导出 {len(rows)} 行，未确认 {excluded} 行，保存至 {path}")
    return 0
