# 本人已发布作品查询

在独立工作树运行 `uv sync --locked --extra history` 并准备本地 `conf.py`。在线查询使用 Patchright 配套的 Chromium，可在虚拟环境中运行 `.venv/bin/patchright install chromium --no-shell`。报表查询不需要登录、浏览器或网络。

## 当前页

```sh
.venv/bin/sau history douyin --account '本人后台昵称' --session /private/path/douyin_example.json
.venv/bin/sau history xiaohongshu --account '本人后台昵称' --session /private/path/xiaohongshu_example.json --format csv
```

仅使用本人已授权的本机 SAU 会话，传入已有文件路径，文件必须由当前用户独占。账号参数是后台显示名。程序核对显示名，不核对唯一账号 ID，重名时应先人工确认。程序不依赖本工具的发布记录，能包含此前由其他方式发布的作品。查询只覆盖当前加载的管理页，不翻页、不进入详情页。管理页改版、验证挑战或昵称不匹配会导致查询失败或字段缺失，必要时改用报表。

| 平台 | 取数范围与已验证字段 | 局限 |
| --- | --- | --- |
| 抖音 | 创作者首页核名，内容管理卡片读取标题、发布时间、播放、点赞、评论、收藏、分享 | 以过去的发布时间和可读播放数推断已发布，排除识别出的草稿、审核中等状态，不能证明当前公开可见 |
| 小红书 | 笔记管理的已发布筛选，读取标题、时间、浏览、评论、点赞、收藏、分享 | 按可见图标形状匹配统计项，眼睛图标归入 reads，未经平台报表交叉验证。图标改变则留空 |
| 视频号 | 仅支持本人报表导入 | 无在线访问，真实报表字段待核对 |

两站实测列表未显示可直接读取的作品 ID 和作品链接。缺项可用含相应列的官方报表补充，不推算链接。显示为万、亿的数值按界面显示精度换算，不能恢复被四舍五入的原值。

## 导入与筛选

```sh
.venv/bin/sau history tencent --account '本人后台昵称' --report /private/path/report.xlsx
.venv/bin/sau history douyin --account '本人后台昵称' --report /private/path/report.csv --published-only --id 00123
.venv/bin/sau history xiaohongshu --account '本人后台昵称' --report /private/path/report.tsv --title '示例'
```

报表应存放在 Git 工作树外的私有目录。支持 UTF-8 CSV、TSV、XLSX 活动工作表，表头需位于前 21 行。至少要有发布时间及标题、作品 ID 或可识别链接之一。支持平台、账号、作品ID、标题、发布时间、作品链接、播放量、阅读量、点赞、评论、收藏、分享、状态及代码 ALIASES 列出的别名。优先使用文本格式保存长 ID。若平台或账号列为空，使用命令行指定值，需自行核实来源。无发布状态时，只有确认整份报表仅含已发布作品才使用 `--published-only`，明确的非发布状态仍会被排除。按上海时区理解发布时间，采集时间为本次读取的 UTC 时间。导入数据的指标截止时间以原报表为准。

每次成功导出在 `~/.local/share/sau-history/` 新建私有文件，默认 JSON，缺项为 null。CSV 缺项为空，数字零保留，可能触发公式的文本加前缀防护。仅保留识别的公开作品链接路径，移除查询参数与片段。原始报表和会话不会写入仓库。无匹配时返回非零，不生成空报表。不提供调度、上传或发布操作。
