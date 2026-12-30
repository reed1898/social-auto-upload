"""Read only published creator history. Never call upload operations."""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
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
    "id": "作品ID 视频ID 笔记ID 动态ID 视频号作品ID",
    "title": "标题 作品标题 作品名称 视频标题 笔记标题 视频描述 动态描述 动态标题 视频名称 视频内容 作品描述",
    "published_at": "发布时间 发表时间 作品发布时间 笔记发布时间 视频发布时间 动态发表时间",
    "url": "链接 作品链接 笔记链接 视频链接",
    "plays": "播放 播放量 播放次数",
    "reads": "阅读 阅读量 阅读次数 观看量 观看次数",
    "likes": "赞 点赞 点赞量 点赞数 点赞次数",
    "comments": "评论 评论量 评论数 评论次数",
    "favorites": "收藏 收藏量 收藏数 收藏次数",
    "shares": "分享 分享量 分享数 转发 转发量 分享次数 转发数 转发次数",
    "status": "状态 作品状态 笔记状态 发布状态",
    "account": "账号 账号名称 视频号名称 视频号昵称",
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


def report_directory(directory):
    """Recognize local Channels exports by their headers, never by filename alone."""
    if (directory.is_symlink() or not directory.is_dir() or directory.stat().st_mode & 0o077
            or directory.stat().st_uid != os.getuid()
            or any((d / ".git").exists() for d in [directory, *directory.resolve().parents])):
        raise ValueError("请使用工作树外本人独占的报表目录")
    matched = skipped = 0

    def recognized(rows):
        # A summary dashboard without publication time and a work key is not a work list.
        try:
            data = records(iter(rows))
            first = next(data)
        except (StopIteration, ValueError):
            return
        if not set(METRICS).intersection(first):
            return
        nonlocal matched
        matched += 1
        yield first
        yield from data

    for path in sorted(directory.iterdir()):
        if (path.name.startswith((".", "~$")) or path.is_symlink() or not path.is_file()
                or path.stat().st_uid != os.getuid() or path.stat().st_nlink != 1):
            continue
        ext = path.suffix.lower()
        if ext not in (".xlsx", ".csv", ".tsv"):
            continue
        before = matched
        if ext == ".xlsx":
            import defusedxml
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
            try:
                for sheet in wb.worksheets:
                    if sheet.sheet_state == "visible":
                        yield from recognized(sheet.values)
            finally:
                wb.close()
        else:
            raw = path.read_bytes()
            try:
                body = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                body = raw.decode("gb18030")
            delimiter = "\t" if ext == ".tsv" or body[:4096].count("\t") > body[:4096].count(",") else ","
            yield from recognized(csv.reader(io.StringIO(body, newline=""), delimiter=delimiter))
        skipped += before == matched
    print(f"本地报表匹配 {matched} 个表，跳过 {skipped} 个不匹配文件")
    if not matched:
        raise ValueError("目录内没有含作品、发布时间和指标的可识别报表")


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
    if raw.get("_verified_detail") is True:
        safe = detail_link(site, text(raw.get("url")))
        if not safe or safe[0] != item_id:
            raise ValueError("详情链接与作品不匹配")
        link = safe[1]
    else:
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
    source.add_argument("--report-dir", type=Path, help="自动识别私有目录中本人视频号报表")
    source.add_argument("--report", type=Path, help="本人后台导出的报表")
    source.add_argument("--session", type=Path, help="抖音或小红书本机 SAU 会话，仅限已授权账号")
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


DETAIL = {
    "douyin": r"https://creator\.douyin\.com/creator-micro/work-management/work-detail/([0-9]{15,22})",
    "xiaohongshu": r"https://creator\.xiaohongshu\.com/statistics/note-detail\?noteId=([a-f0-9]{24})",
}
LABEL_MAP = {"reads": "观看数", "likes": "点赞数", "comments": "评论数",
             "favorites": "收藏数", "shares": "分享数"}
ICONS = {"6dea39a3066198df": "reads", "c314fd37ee2273df": "comments",
         "458830fd364727b8": "likes", "6d1a511b8ff35cc2": "favorites",
         "2c6b226ac8247f2f": "shares"}


def detail_link(site, url):
    clean = url.split("#")[0]
    if site == "douyin":
        clean = clean.split("?")[0]
    if site not in DETAIL:
        return None
    match = re.fullmatch(DETAIL[site], clean)
    return (match[1], clean) if match else None


def deduplicate(rows):
    result = {}
    for row in rows:
        key = (row["platform"], row["account"], row["id"] or
               (row["title"], row["published_at"]))
        if key in result and row != result[key]:
            raise ValueError("重复作品记录存在冲突，请核对来源")
        result[key] = row
    return list(result.values())


async def guard(page, site):
    url = urlsplit(page.url)
    if (url.scheme != "https" or url.netloc != urlsplit(PAGES[site]).netloc
            or "login" in url.path or await page.get_by_text(
                re.compile("安全验证|访问受限|请完成验证|操作频繁|扫码登录|请先登录|访问过于频繁")
            ).first.is_visible()):
        raise ValueError("页面要求验证或超出允许范围，停止读取")


async def load_cards(page, site):
    dy = site == "douyin"
    cards = page.locator('[class*="creator-work-card-"]:visible' if dy else ".note-card:visible")
    await cards.first.wait_for(timeout=15000)
    pattern = r"^作品\s*\((\d+)\)$" if dy else r"^全部\s*(\d+)$"
    total = re.search(pattern, await page.locator("body").inner_text(), re.M)
    total = int(total[1]) if total else None
    for _ in range(100):
        await guard(page, site)
        n = await cards.count()
        if n == total or await page.get_by_text("没有更多作品", exact=True).first.is_visible():
            break
        await cards.last.scroll_into_view_if_needed()
        await cards.last.hover(timeout=5000)
        await page.mouse.wheel(0, 800)
        for _ in range(20):
            await asyncio.sleep(.25)
            if await cards.count() > n:
                break
        else:
            await guard(page, site)
            break
    loaded = await cards.count()
    print(f"页面总数 {total}，已加载 {loaded}，总数一致 {loaded == total}", flush=True)
    return cards


async def douyin_card(card):
    stamp = (await card.locator('[class*="__publish-"]').inner_text()).splitlines()
    body = await card.inner_text()
    if re.search(r"^(审核中|未发布|定时发布|草稿|已删除|未通过|发布失败|已下架)$", body, re.M):
        return None
    row = {"title": await card.locator('[class*="__title-"]').inner_text(),
           "published_at": stamp[0], "_visibility": "私密" if "私密" in stamp else "未核实公开范围"}
    for metric in await card.locator('[class*="metric-item-container-"]:visible').all():
        key = KEYS.get((await metric.locator('[class*="metric-label-"]').inner_text()).strip())
        if key in METRICS:
            row[key] = await metric.locator('[class*="metric-value-"]').inner_text()
    return row


async def note_card(card):
    row = {"title": await card.locator(".note-card__title").inner_text(),
           "published_at": await card.locator(".note-card__time").inner_text(),
           "_visibility": "已发布筛选"}
    for stat in await card.locator(".note-card__stat:visible").all():
        icon = stat.locator("svg path")
        if await icon.count() == 1:
            shape = await icon.get_attribute("d") or ""
            key = ICONS.get(hashlib.sha256(shape.encode()).hexdigest()[:16])
            if key:
                row[key] = await stat.inner_text()
    return row


def compare_metrics(row, labels):
    missing = []
    for key, label in LABEL_MAP.items():
        val = count(row.get(key))
        if val is None or val != count(labels.get(key)):
            row[key] = None
            missing.append(label)
    return "未确认 " + "、".join(missing) if missing else "五项与详情标签一致"


async def read_detail(page, card, site, row):
    dy = site == "douyin"
    if dy:
        target = card.locator('[class*="__title-"]')
    else:
        target = card.locator(".note-card__action-btn").nth(2)
        await target.hover(timeout=5000)
        await page.get_by_text("查看数据", exact=True).first.wait_for(timeout=3000)
    async with page.context.expect_page(timeout=16000) as new_page:
        await target.click(timeout=6000)
    detail = await new_page.value
    try:
        await detail.wait_for_load_state("domcontentloaded", timeout=20000)
        await guard(detail, site)
        safe = detail_link(site, detail.url)
        if not safe:
            raise ValueError("详情页链接无法核实，停止读取")
        title = detail.locator('[class*="__title-"]:visible' if dy else ".note-copy .note-title:visible").first
        await title.wait_for(timeout=20000)
        await guard(detail, site)
        # A visible skeleton can precede the actual title and publication time.
        def compact(value):
            return re.sub(r"[\s\u200b\ufeff]+", "", value)

        for _ in range(24):
            same_title = compact(row["title"]) == compact(await title.inner_text())
            same_stamp = compact(row["published_at"]) in compact(await detail.locator("body").inner_text())
            if same_title and same_stamp:
                break
            await asyncio.sleep(.25)
        await guard(detail, site)
        if detail_link(site, detail.url) != safe:
            raise ValueError("页面已切换，停止读取")
        if not same_title or not same_stamp:
            # Keep only the verified list fields. Never attach an ambiguous ID.
            row["_verification"] = f"详情未匹配，标题一致 {same_title}，时间一致 {same_stamp}"
            if not dy:
                for key in LABEL_MAP:
                    row[key] = None
            if not dy or count(row.get("plays")) is not None:
                row["status"] = "已发布"
            return
        row.update(id=safe[0], url=safe[1], _verified_detail=True, status="已发布")
        if dy:
            row["_verification"] = "详情标题时间一致，列表文字标签"
        else:
            await detail.get_by_text("分享数", exact=True).first.wait_for(timeout=10000)
            labels = {}
            for key, label in LABEL_MAP.items():
                block = detail.locator(".block-container:visible").filter(
                    has=detail.get_by_text(label, exact=True))
                if await block.count() == 1:
                    lines = (await block.inner_text()).splitlines()
                    if label in lines and lines.index(label) + 1 < len(lines):
                        labels[key] = lines[lines.index(label) + 1]
            row["_verification"] = compare_metrics(row, labels)
    finally:
        await detail.close()


async def visible_rows(page, site, account):
    await guard(page, site)
    if page.url.split("?")[0].rstrip("/") != PAGES[site]:
        raise ValueError("未到达预期管理页")
    if site == "xiaohongshu":
        await verify_identity(page, account)
        tab = page.locator(".notes-container .tab-item").filter(has_text=re.compile("^已发布$"))
        await tab.click(timeout=8000)
        await page.locator(".tab-item--active").filter(has_text=re.compile("^已发布$")).wait_for(timeout=8000)
    cards = await load_cards(page, site)
    result = []
    for index, card in enumerate(await cards.all(), 1):
        await guard(page, site)
        row = await (douyin_card(card) if site == "douyin" else note_card(card))
        if row is None:
            continue
        if site == "douyin" and row["_visibility"] == "私密":
            row.update(status="已发布", _verification="私密，仅保留列表信息，未核验详情")
            result.append(row)
            print(f"第 {index} 条私密，跳过详情", flush=True)
            continue
        try:
            await read_detail(page, card, site, row)
        except ValueError:
            print(f"第 {index} 条未通过核验", flush=True)
            raise
        except Exception as exc:
            raise ValueError(f"第 {index} 条页面结构或加载异常 {type(exc).__name__}，停止读取") from None
        result.append(row)
        print(f"第 {index} 条 {row['_verification']}", flush=True)
    return result, False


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
        except ValueError:
            raise
        except Exception as exc:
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
    elif args.report_dir:
        if args.site != "tencent":
            raise ValueError("自动识别目录仅支持视频号报表")
        source, confirmed = report_directory(args.report_dir), args.published_only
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
        item["visibility"] = raw.get("_visibility") if args.session else None
        item["verification"] = raw.get("_verification") if args.session else "报表"
        rows.append(item)
    if not rows:
        raise ValueError("没有可确认的匹配作品，请核对状态、账号、筛选条件或报表列名")
    before = len(rows)
    rows = deduplicate(rows)
    print(f"重复记录 {before - len(rows)}")
    path = export(rows, args.format)
    scope = "管理页可见历史" if args.session else "导入报表"
    print(f"{scope}，导出 {len(rows)} 行，未确认 {excluded} 行，保存至 {path}")
    return 0
