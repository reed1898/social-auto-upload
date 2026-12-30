# 单片发布保护

## 抖音和小红书

仅适用于允许使用网页自动化、有权发布且需标注 AI 的作品。准备本机私有 JSON 清单和仅本人可读的独立会话文件，均放在仓库外。以下是不可直接投递的示例，素材路径相对于清单。

```json
{
  "site": "douyin",
  "name": "Example",
  "uid": "example-id",
  "expected_count": 2,
  "title": "示例标题",
  "body": "示例说明\n示例署名",
  "required_text": "示例署名",
  "keywords": ["示例标题", "示例说明"],
  "ai_generated": true,
  "video": "sample.mp4",
  "cover": "sample.png",
  "sha256": "replace-with-file-digest"
}
```

先运行 `sau single douyin --brief brief.json --session state.json`。小红书将命令和清单的平台均改为 `xiaohongshu`。默认只查账号、管理页和可见草稿。需已有作品且加载条数匹配。标题及关键词按字面匹配，无法识别改名的同片，也无法排除其他设备未同步的草稿。请核实素材权利和其他在途操作。

仅在确认正式发布时追加 `--publish-once`。此选项会真实上传并尝试立即发布。按平台与文件摘要在本机 `~/.local/share/sau-single` 防重，同平台不同账号也共享记录。仅当程序明确记录发布前失败、后台复核无冲突时可再加 `--recover-editor` 恢复一次。点击前写入的 .sent 表示已尝试，不能据此推断成功。受理未知请查后台，不要删除记录重试。平台未显示音乐警告不能证明授权。

## 视频号

原生命令 `sau tencent upload-video` 可选 `--publish-once`，仅限立即发表，不能搭配草稿或定时。每次调用最多选择一次视频、点击一次发表，缺少 AI 标注或未收到明确成功提示即停止。仍依赖视频号助手网页，未增加独立接口、跨进程防重或账号与历史查重。需提前独立核实，受理不明禁止重新调用。
