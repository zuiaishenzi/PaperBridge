# PaperBridge 两个 BAT 工具

两个 BAT 放在项目根目录，使用相邻的 `tools`、`installer` 和内置 Python，不要单独移走 BAT。没有内置 Python 时尝试系统 `python`。

## 上传 GitHub：Publish-GitHub.bat

双击后发布当前版本到固定仓库 `zuiaishenzi/PaperBridge`。先验证本地安装包和源码一致；发布对应源码与第三方源码，Releases 附件只放一个一键安装 EXE。不上传个人配置、密钥、缓存、文献、译文和清理日志。

首次使用可能要求 GitHub CLI 网页登录；使用自己的 zuiaishenzi 账户，不要将密钥写入 BAT。需要 Git for Windows。已公开版本不会被覆盖；代码修改后需要先更新版本并重新构建安装程序。

若该版本的相同安装包已经发布，仍可更新 main 分支中的辅助 BAT、工具与说明，不改写已发布的安装包、标签或对应源码分支。

仅检查、不上传：`Publish-GitHub.bat --dry-run`。

## 清理历史副本与结果缓存：Clean-Zotero-PaperBridge.bat

先正常关闭 Zotero，并等待翻译任务结束。双击 BAT：

1. 自动发现 Zotero 配置和数据目录；多配置时选择一个。无法定位时可以输入含 `zotero.sqlite` 的数据目录。
2. **先逐项列出拟删除文件的完整路径、保留的托管译文/报告、保留原文和预计释放空间。此时没有删除。** 完整 JSON 与可直接打开的 TXT 清单保存在项目 `output/cleanup-logs`，包含私人文件路径，不会被发布工具上传。
3. 查看清单后，输入 `CLEAN` 执行；回车或其他输入取消。预览后若数据库或文件已变化，会停止并要求重新扫描。程序不会自动关闭或终止 Zotero。

清理规则：

- 只清理带 PaperBridge 报告、符合 mono/dual 命名的**未托管生成副本**。必须找得到原文附件，且有同一文献下的非回收站托管 PDF，与生成副本 SHA256 完全一致；有原文指纹时也须验证。
- 托管位置缺少报告时，先补存并修正报告内的路径，再删除生成位置的 PDF 和报告副本。已有报告的修复索引冲突则保留两份、跳过清理。其他未匹配输出不会被删除。
- 所有 Zotero 已登记的原文、附件及其报告均保留。不会删除 Zotero 中的附件记录、其他托管版本或回收站内容，不直接改写 Zotero 数据库。
- 清理已识别的 PaperBridge 翻译、本地 OCR 和版面识别结果 JSON 缓存；模型、字体、配置、加密密钥、其他未知缓存及运行时依赖保留。包含已识别安装目录中受管理旧版本的版面结果缓存，不删除旧引擎本身。清理结果缓存后重新翻译可能产生 API 费用。
- 缺少报告、找不到托管副本、内容不同、指纹不符、报告冲突、链接/目录联接等情况跳过，在清单中写明原因。不按文件名相似度猜测，更不会删除原 PDF。

仅列出、不删除：`Clean-Zotero-PaperBridge.bat --dry-run`。

保留结果缓存、只清理已校验副本：`Clean-Zotero-PaperBridge.bat --keep-cache`。

手动指定位置：`Clean-Zotero-PaperBridge.bat --data-dir "D:\Zotero数据目录" --profile "D:\Zotero配置目录"`。参数仅是示例；目录由本机检测或自行选择，不依赖固定盘符。

本工具不会自动处理所有历史格式。无法确认的文件宁可保留；清单中的跳过项需自行核对。此处的清理主要释放磁盘空间，不等同于减少 Zotero 当前进程的内存占用。
