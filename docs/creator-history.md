# 本人作品历史与逐条表现

在独立工作树运行 `uv sync --locked --extra history` 并按项目说明准备本地 `conf.py`。在线查询使用 Patchright 配套的 Chromium，可在虚拟环境中运行 `.venv/bin/patchright install chromium --no-shell`。报表模式不需要浏览器、登录或网络。

## 在线查询

```sh
.venv/bin/sau history douyin --account '本人后台昵称' --session /private/path/douyin_example.json
.venv/bin/sau history xiaohongshu --account '本人后台昵称' --session /private/path/xiaohongshu_example.json --format csv
```

使用本人授权的本机会话，文件须归当前用户独占，命名为平台名加下划线、本地别名及 .json。程序核对后台显示名，重名时应先人工确认。遇到登录、访问限制、验证或页面结构异常时停止。遵守设备使用规则，若设备有桌面锁，请在锁内运行。

查询从创作者管理页滚动载入记录，可覆盖用其他方式发布的作品。程序报告页面总数与已加载数，二者不一致时视为部分结果。若出现连续五秒无新增或达到一百次滚动上限，程序停止向下加载。结果限本人后台可见范围，不能证明当前公开可见，也不能涵盖已删除或平台隐藏的历史。

| 站点 | 取数与交叉核验 | 限制 |
| --- | --- | --- |
| 抖音 | 在创作者首页核名，管理页按文字标签读取播放、点赞、评论、收藏和分享。通过作品标题进入详情 | 私密作品仅保留列表可见字段，不打开详情，不推断链接或缺失指标。排除识别出的未发布、审核、下架等状态。若详情未匹配，仅保留具备过去发布时间和播放数的列表项并标注 |
| 小红书 | 在笔记管理页选择已发布。仅在悬停确认“查看数据”后进入详情。逐条比对眼睛、心形、评论、星形、分享图标与观看数、点赞数、评论数、收藏数、分享数 | 观看数归入 reads。任一图标或标签无法识别、缺值、数字不一致，该项留空并记录。详情无法匹配时五项均留空 |
| 视频号 | 仅导入本人已导出的明细文件 | 未实现在线读取。字段别名使用合成报表测试，需按本人实际表头核对 |

两站详情标题及发布时间与列表一致后，才从官方详情地址解析作品 ID。仅保留白名单后台路径和必要的笔记 ID，链接需登录，无公开分享含义。可见的万、亿按显示精度换算。后台数字更新、显示精度差异都会影响比对。

## 本机报表

```sh
.venv/bin/sau history tencent --account '本人后台昵称' --report /private/path/report.xlsx
.venv/bin/sau history tencent --account '本人后台昵称' --report-dir /private/path/exports --published-only
.venv/bin/sau history douyin --account '本人后台昵称' --report /private/path/report.csv --published-only --id 00123
.venv/bin/sau history xiaohongshu --account '本人后台昵称' --report /private/path/report.tsv --title '示例'
```

只在已确认文件全为本人已发布作品，且文件缺少明确状态时用 `--published-only`。明确的非发布状态仍排除。若平台或账号列为空，将采用命令行指定值，需自行核实来源。报表应放在 Git 工作树外的私有目录。目录模式只用于单个视频号的专用目录，运行一次扫描一层，无常驻任务。自动匹配 UTF-8、GB18030 编码的 CSV、TSV 和 XLSX 可见工作表，跳过临时文件、符号链接和无明细表头的汇总表。单文件模式支持 UTF-8 CSV、TSV 和 XLSX 活动工作表。

表头需位于前 21 行，至少有发布时间及标题、作品 ID 或可识别链接之一，目录模式还需要至少一项指标。支持平台、账号、作品ID、标题、发布时间、作品链接、播放量、阅读量、点赞、评论、收藏、分享、状态及代码 ALIASES 中的别名。应以文本格式保存长 ID。以平台、账号、作品 ID 去重，无 ID 时按标题和发布时间匹配，同键异值中止防止覆盖。不同采集时间的快照请分开导入。

## 输出

结果保存在 `~/.local/share/sau-history/`，目录权限 700，文件权限 600。发布时间按上海时间解释，采集时间为本次读取的 UTC 时间。导入数据指标截止时间以报表为准。JSON 缺项为 null，CSV 缺项为空，数字零保留。CSV 对可能触发公式的文本加前缀。报表链接仅接受识别的公开作品路径，移除查询参数与片段。无匹配时返回非零，不生成空报表。程序不提供调度、上传或发布操作。
