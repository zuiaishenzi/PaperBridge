# 第三方版权、来源与许可声明

PaperBridge 是个人自用、实验性集成项目，不是独立原创的 PDF 翻译排版内核或上游官方发行版。代码采用 GNU AGPL v3；第三方材料继续采用各自许可证，不因打包改变权利归属。本文件不替代许可证原文，也不声称能够消除一切法律风险。

公开发行整理日期：2026-12-10。项目源码：https://github.com/zuiaishenzi/PaperBridge 。本项目的定制代码主要在 `paperbridge/`、`zotero/`、`installer/` 和根目录任务入口；修改涉及桥接、任务隔离、配置、PDF 区域恢复、排版/公式/链接修复及升级部署。原上游包未通过不明 `pip upgrade` 替换，定制适配以本项目代码和运行时 hooks 为主。

## 核心软件

- **PDFMathTranslate-next 2.9.0**：https://github.com/PDFMathTranslate/PDFMathTranslate-next ，AGPL-3.0。保留该项目及贡献者的版权、许可和修改记录。
- **BabelDOC 0.6.2**：https://github.com/funstory-ai/BabelDOC ，AGPL-3.0。使用其 PDF 中间表示、版面分析、公式及字体处理与排版流程。
- **zotero-pdf2zh**：https://github.com/guaguastandup/zotero-pdf2zh ，AGPL-3.0。参考其 Zotero 集成思路和使用流程；不表示本仓库是其官方分支或由其背书。
- **PyMuPDF / MuPDF（Artifex Software 及贡献者）**：https://github.com/pymupdf/PyMuPDF 、https://mupdf.com/ 。排版运行环境为 PyMuPDF/MuPDF 1.25.2，导出环境为 1.28.2，采用 AGPL 分发路径，不声称具有商业许可。保留版权、许可及 PDF 生成器信息。对应版本的绑定与原生库源码均在 Release 正文链接的对应源码分支提供。
- **CPython 3.12.15（Python Software Foundation 及贡献者）**：https://www.python.org/ ，许可文本见 `licenses/CPython-LICENSE.txt`。Windows/.NET 系统组件不被本项目重新授权。
- 其余 Python 包及所带原生库以各自许可提供，包括 MIT、BSD、Apache、MPL、GPL/LGPL 及相关例外。逐包版本、原始许可元数据和保留文本索引见 `THIRD_PARTY_COMPONENTS.json`；不得仅依据本项目总许可证判断某个组件。

## 模型与资源

- **DocLayout-YOLO 代码**：https://github.com/opendatalab/DocLayout-YOLO ，其代码仓库声明 AGPL-3.0。
- **实际使用的 ONNX 权重**：https://huggingface.co/wybxc/DocLayout-YOLO-DocStructBench-onnx ，转换自 https://huggingface.co/juliozhao/DocLayout-YOLO-DocStructBench 。两份模型卡声明 Apache-2.0，记录于 `licenses/models/`；不要把代码、权重及其训练数据的许可混为一谈。模型文件校验值见发行组件清单。
- **BabelDOC-Assets**：https://github.com/funstory-ai/BabelDOC-Assets ，用于字体、CMap 等资源。资源各有许可，不将整个资源仓库一概宣称为 AGPL。
- **Adobe CMap resources**：https://github.com/adobe-type-tools/cmap-resources ，保留 `licenses/cmap/` 中的版权与许可声明。
- **tiktoken 与编码资源**：https://github.com/openai/tiktoken ，保留 MIT 版权文本和已分发包中的第三方声明。本项目不分发商业大语言模型权重。

## 字体

发行字体未作为本项目原创字体重新命名或单独销售；保留字体文件内版权、许可及保留字体名称。逐文件 SHA256、嵌入版权和许可文字见组件清单及 `licenses/fonts/`。

- **Go Noto Kurrent**：https://github.com/satbyy/go-noto-universal 。生成脚本为 Unlicense，**生成的字体为 OFL-1.1**，不能将两者混同。保留原 Noto Project Authors 声明。
- **Noto Sans / Noto Serif**：Noto 项目作者，OFL-1.1。
- **Source Han Sans / Serif 的 TrueType 发行**：https://github.com/Pal3love/Source-Han-TrueType ，及其 Adobe/Google/贡献者上游，OFL-1.1。
- **LXGW WenKai GB / TC**：https://github.com/lxgw/LxgwWenKaiGB 、https://github.com/lxgw/LxgwWenkaiTC ，OFL-1.1。
- **Klee One**：https://github.com/fontworks-fonts/Klee ，OFL-1.1。
- **Maru Buri**：NAVER Corporation / NAVER Cultural Foundation。官方说明确认同样适用其开放字体许可/OFL-1.1，并列出保留字体名称 MaruBuri；原文及版权见 `licenses/fonts/NAVER-MaruBuri-notice.txt`，来源 https://help.naver.com/service/30016/contents/18088?osType=PC 。

## 对应源码及再分发

同版本 Release 正文链接到 `source-v<版本>` 分支及该分支的 ZIP 下载，包含本项目对应源码、构建/安装脚本、许可证、版本索引和实际的上游源码归档，Release 附件仅含一键安装 EXE。`THIRD_PARTY_SOURCE_INDEX.json` 记录上游地址、版本、校验值及声明来源；对应源码分支包含实际源码文件，并非仅有上游链接。历史版本的源码及仍被旧升级清单引用的附件应保留。

若修改或再分发，应继续依各许可证提供对应源码、保留署名和修改说明；AGPL 网络交互义务按其第 13 条适用。源码归档中的第三方测试资源保留其上游说明，不代表本项目对其另行授予权利。未附带本项目用户提供的测试论文、密钥、配置、日志或翻译缓存。

Zotero、PDFMathTranslate、BabelDOC、MuPDF 及其他名称或商标归其权利人所有。提及不表示授权、合作或背书。对来源或许可有异议，请向本仓库 Issues 提供具体文件与依据，核实后修订或调整分发。
