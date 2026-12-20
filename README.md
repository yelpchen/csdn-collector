# CSDN 采集清洗工具

输入关键词或粘贴一篇 CSDN 博客链接，将可完整阅读的文章保存为 UTF-8 Markdown。程序会清理代码行号和复制按钮，保留代码块与 KaTeX 公式，并把正文图片下载到文章旁边，方便在 Obsidian 中离线阅读。

支持关键词和博主增量巡检、SimHash 近似去重、本地 FTS5 中文全文检索，以及按分类和作者生成 Obsidian 目录。

**[下载 v0.3.0 安装包（Windows x64 · MSI · 19.4 MiB）](https://github.com/yelpchen/csdn-collector/releases/download/v0.3.0/CSDN-Collector-0.3.0-x64.msi)** · [查看发布说明](https://github.com/yelpchen/csdn-collector/releases/tag/v0.3.0)

安装版自带运行环境，无需另装 Python。安装可离线完成，在线采集需要联网。

[快速开始](#快速开始) · [导入会话](#导入浏览器会话) · [图片与配置](#图片与高级设置) · [定时监控](#博主与定时监控) · [本地知识库](#本地知识库) · [命令行](#命令行) · [常见问题](#常见问题) · [项目参考与致谢](#项目参考与致谢)

## 快速开始

### 在 Windows 上安装

1. [下载 CSDN-Collector-0.3.0-x64.msi](https://github.com/yelpchen/csdn-collector/releases/download/v0.3.0/CSDN-Collector-0.3.0-x64.msi)。如果从 Releases 页面下载，请在 **Assets** 下选择 `.msi` 文件。
2. 双击安装包，按需勾选 **创建桌面快捷方式**，点击 **安装**。程序安装到当前用户的 `%LOCALAPPDATA%\Programs\CSDN Collector`。
3. 安装完成后，在开始菜单搜索 **CSDN Collector**，或双击桌面快捷方式启动。接下来可以[保存第一篇文章](#保存第一篇文章)。

<details>
<summary>校验安装包完整性（SHA-256）</summary>

v0.3.0 安装包未进行代码签名。请从本仓库的 Releases 页面下载，在文件所在目录打开 PowerShell，执行以下命令。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\CSDN-Collector-0.3.0-x64.msi
```

将输出中的 `Hash` 与下方值比较，字母大小写不影响结果。如果不一致，请勿运行该文件。

```text
9a58fe8a41f2231c25c45f7a948b091686b964bdb55be200d15b3b38f7184414
```

</details>

**从便携版迁移**　安装版不会自动导入旧会话和笔记。在 **图片与高级设置** 中将默认输出目录设为原来的 `output` 目录，保存后到 **本地知识库** 点击 **重新扫描本地目录**。需要在线采集时，可在新程序中[重新导入会话](#导入浏览器会话)。

**卸载**　关闭程序，在 Windows 设置的 **应用 → 已安装的应用** 中找到 **CSDN Collector**，选择 **卸载**。卸载会保留个人配置、文章、知识库和会话文件。若不想保留登录凭证，请在卸载前点击 **清除会话**。

### 从源码运行

从 GitHub 克隆或下载源码时，需要 **64 位 Python 3.12**，安装时保留 Tcl/Tk 组件。以下命令在 Windows PowerShell 中运行，已在 Python 3.12.10 和 Tk 8.6 环境验证。

```powershell
git clone https://github.com/yelpchen/csdn-collector.git
Set-Location .\csdn-collector
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe entry.py
```

如果已经下载并解压源码，直接在包含 `entry.py` 的目录打开 PowerShell，从创建虚拟环境那行开始即可。依赖通过预编译 wheel 安装，无需本地 C/C++ 编译器。

### 保存第一篇文章

1. 在 **搜索与单篇采集** 中输入 `脑电信号处理`，选择数量 `3` 和 **综合推荐**。也可以直接粘贴单篇链接，例如 `https://blog.csdn.net/weixin_30899023/article/details/172219478`。
2. 确认保存目录，点击 **开始采集**。如果出现访问验证提示，按下方步骤导入会话，再点击 **继续采集**。
3. 查看日志中的保存路径，点击 **打开输出目录**。用 Markdown 阅读器打开文件，或将整个输出目录作为 Obsidian 仓库打开。

采集数量限定本次处理的搜索结果数。已存在、需要额外阅读权限或下载失败的文章也占用名额，因此实际保存篇数可能更少。

## 导入浏览器会话

> [!WARNING]
> cURL、Cookie 和 `session.json` 可能包含登录凭证。程序将会话以明文保存在本机。只导入自己的 CSDN 请求，勿将这些内容贴到 Issue、聊天或公开仓库。使用结束后可点击 **清除会话** 删除本地文件。

1. 点击 **打开浏览器**，在系统浏览器中正常登录 CSDN，按站点提示完成验证。
2. 按 `F12` 打开 **网络（Network）** 面板，按 `F5` 刷新。找到地址包含 `/article/details/`、类型为 `document` 的文章主请求，右键选择 **复制 → 复制为 cURL (cmd)** 或 **复制为 cURL (bash)**。
3. 回到程序，点击 **从剪贴板导入 cURL / Cookie 并测试**。测试会显示文章标题、可见字数或访问限制，不会把测试文章保存到输出目录。

程序只解析复制的文本，不执行命令，也不读取浏览器本地数据库。还支持 **复制为 PowerShell** 和纯 Cookie。推荐复制完整请求，以便同时导入对应的 `User-Agent`、`sec-ch-ua*` 和 `Accept-Language`。

**会话可连接** 只表示能获得测试页正文。每篇文章仍需单独判断阅读权限。程序遇到站点验证时暂停，遇到关注、登录或付费截断时跳过，不尝试绕过限制。

## 文件如何保存

关键词采集按关键词分类。单篇链接默认按作者 ID 分类，如果其他分类中只有一份该文章的存档，程序会复用原目录。下图是含图文章的示例结构。

```text
output/
└── 脑电信号处理/
    ├── 123456789_示例文章.md
    └── assets/
        └── 123456789/
            ├── img_01.png
            └── img_02.gif
```

每篇 Markdown 的 YAML 文件头包含 `title`、`article_id`、`author`、`published_at`、`url` 和 `tags`。正文通过 `./assets/123456789/img_01.png` 这样的相对路径引用图片。**迁移笔记时，请将 Markdown 和对应的 `assets` 目录一起复制。**

## 图片与高级设置

在 **图片与高级设置** 中调整选项，点击 **保存设置** 后，下一次采集使用新设置。**恢复默认** 会立即保存默认值。

| `config.yaml` 字段 | 默认值 | 作用 |
| --- | --- | --- |
| `download_images` | `true` | 下载正文图片并改写 Markdown 引用 |
| `strip_watermark` | `true` | 优先请求移除 `x-oss-process` 参数后的 CSDN 图片地址 |
| `overwrite` | `false` | 默认跳过已有文章，开启后允许覆盖重采 |
| `min_delay` | `1.5` | 文章和搜索请求的最小随机间隔，单位为秒 |
| `max_delay` | `3.0` | 最大随机间隔，须大于或等于最小值 |
| `output_dir` | `output` | 默认输出根目录，支持绝对路径或相对路径 |

源码版从项目根目录读取 `config.yaml` 和 `session.json`，打包版从 EXE 所在目录读取。两者默认各自保存配置与会话。`output_dir` 的相对路径也从各自的目录解析。

- **补齐已有文章的图片** 同时开启下载图片和覆盖重采，保存设置，再粘贴原文链接重新采集。完成后建议关闭覆盖，避免覆盖手动编辑的笔记。
- **原图与回退** 仅对 `csdnimg.cn` 及其子域移除指定参数。原图不可用时回退到原链接，无法消除已经写入图片像素的水印。
- **离线阅读** 图片请求间隔为 0.15～0.35 秒。单张图片下载失败时，程序记录警告并保留远程链接，该图仍需联网查看。正文没有可下载图片时不会创建空图片目录。

## 博主与定时监控

- **单次采集**：在「搜索与单篇采集」中选择「博主最新」或「博主历史」，输入博主 ID 或主页地址。「博主最新」优先查 RSS，订阅不可用时回退到列表首页。「博主历史」按每页 20 篇分页，最多可选 100 篇。RSS 一次返回的条目可能少于所选数量。
- **添加监控**：进入「定时监控」，选择「关键词」或「博主」，填写内容、每次上限和间隔小时数。关键词还可以限制查询页数。添加、删除和切换定时开关会自动保存到 `config.yaml`。
- **运行条件**：可立即巡检全部项目。开启定时监控后，程序会在启动时检查已启用的项目，随后按各自间隔串行执行。关闭程序即停止，不会安装系统服务。定时监控忽略手动覆盖开关，始终跳过已有文章。
- **访问验证**：收到 401、403、521 或验证页时，巡检立即停止并关闭自动监控。请在浏览器完成验证，重新导入会话，确认连接后手动开启。文章、RSS 和列表接口的可用性可能不同。

## 本地知识库

程序启动时扫描默认输出目录内的 Markdown，读取 YAML 文件头和正文，自动排除 `INDEX.md`。在「本地知识库」里输入「电极」「滤波」「Git」等词，按回车查看高亮摘要和正文预览。点击搜索结果可以打开 Markdown、所在文件夹或原网页。每次最多显示 200 篇。

- 数据库 `kb.db` 与程序放在一起，按输出根目录区分索引。FTS5 对中文逐字切分，对英文和数字保留完整词元，优先按 BM25 排序并用子串查询补充命中。
- 手动修改或移动文章后，点击「重新扫描本地目录」。程序更新索引并重建分类和博主目录 `INDEX.md`。同名非程序生成的目录会先备份为 `INDEX-original-*.bak`。
- SimHash 默认开启。对不同文章 ID，若正文 64 位指纹的汉明距离不超过 3，程序会记录 `DUPLICATE_CONTENT` 和原文标题并跳过保存。相似度仅是启发式判断，恢复默认或降低阈值可以调整筛选。覆盖重采时不拦截，存量同步也不删除重复文件。
- 配置字段包括 `simhash_enabled`、`simhash_threshold`、`monitor_enabled` 和 `watch_items`。下例含两条示例监控，定时开关默认关闭。

```yaml
simhash_enabled: true
simhash_threshold: 3
monitor_enabled: false
watch_items:
  - {kind: keyword, value: "脑电信号处理", limit: 10, interval_hours: 12, pages: 2}
  - {kind: author, value: "qq_41803278", limit: 5, interval_hours: 24, pages: 1}
```

## 命令行

在源码根目录中执行。命令行默认复用同目录下的配置及会话文件，`--out` 可为本次任务指定其他目录。

```powershell
.\.venv\Scripts\python.exe -m csdn_collector.cli --help
.\.venv\Scripts\python.exe -m csdn_collector.cli search "脑电信号处理" --limit 3
.\.venv\Scripts\python.exe -m csdn_collector.cli url "https://blog.csdn.net/weixin_30899023/article/details/172219478" --out .\output
```

## 测试与打包

关闭正在运行的打包版，在源码根目录运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe entry.py --self-test
.\build_exe.ps1
```

[打包脚本](build_exe.ps1) 优先使用已激活的虚拟环境，否则使用项目下的 `.venv`。脚本调用 PyInstaller 生成无控制台的目录版程序，并自动测试 GUI 初始化。启动位置为 `dist\csdn-collector\csdn-collector.exe`。

重新打包前，脚本会临时移出目标目录中已有的 `session.json`、`config.yaml`、`output\`、`kb.db` 及其 WAL、SHM 和日志文件，结束时尝试恢复。若恢复失败，请根据控制台提示检查 `.collector-backup-` 开头的备份目录。分发程序时可使用 `build\desktop-stage\csdn-collector\` 中的构建副本，发布前确认其中没有个人会话或采集结果。

## 常见问题

| 现象或日志 | 处理方式 |
| --- | --- |
| HTTP 401、403、521 或安全验证页 | 在浏览器中正常完成验证，重新导入文章主请求，再点击 **继续采集**。程序会按当前条件重新查询。 |
| `FOLLOW_REQUIRED`、`LOGIN_REQUIRED`、`VIP_PAYWALL` | 当前只能读取部分正文，程序已跳过。请在浏览器确认本人是否具备完整阅读权限。 |
| `CLIPPED_UNKNOWN` | 检测到截断标记或阅读遮罩。请先在浏览器核对原文是否完整。 |
| 已导入会话，命令行仍提示验证 | 检查是否只在打包版中导入过会话。命令行使用源码根目录的 `session.json`，可通过源码版 GUI 导入。 |
| 文章已保存但缺少图片 | 查看日志是否出现图片下载警告，确认已开启下载图片。对本地已有文章还需开启覆盖重采。 |

请仅保存有权访问和使用的内容，遵守站点规则、作者授权和访问频率限制。

## 项目参考与致谢

感谢以下项目的作者和维护者。前期调研时，我们查阅了这些项目的文档和部分源码，了解如何发现文章、提取正文并导出 Markdown。使用本工具无需安装这四个项目。

| 参考项目 | 调研内容 |
| --- | --- |
| [Qalxry/csdn2md](https://github.com/Qalxry/csdn2md) | 从博主主页和专栏收集文章链接，定位正文，将 KaTeX 公式和代码块转换为 Markdown。 |
| [axzml/CSDNExporter](https://github.com/axzml/CSDNExporter) | 单篇文章导出、专栏批量导出，以及从 HTML 正文生成 Markdown 的流程。 |
| [ds19991999/csdn-spider](https://github.com/ds19991999/csdn-spider) | 按博主用户名查找文章，以及配置请求头和 Cookie 的方式。 |
| [didilili/MagicMD](https://github.com/didilili/MagicMD) | 根据已有的 URL 列表批量转换文章，跳过已导出的文件。 |

### 直接依赖与构建工具

下表列出 [requirements.txt](requirements.txt) 中的全部项目。使用 Windows 安装版时无需手动安装这些依赖。

| 项目 | 在本工具中的用途 |
| --- | --- |
| [curl_cffi](https://github.com/lexiforest/curl_cffi) | 发送搜索、博主巡检、文章和图片下载请求。 |
| [certifi](https://github.com/certifi/python-certifi) | 为 HTTPS 证书验证提供根证书集合，随桌面程序一起打包。 |
| [Beautiful Soup 4](https://www.crummy.com/software/BeautifulSoup/bs4/) | 解析 HTML，识别正文截断提示，提取元数据并清理正文。 |
| [markdownify](https://github.com/matthewwithanm/python-markdownify) | 将清洗后的 HTML 正文转换为 Markdown。 |
| [PyYAML](https://github.com/yaml/pyyaml) | 读写配置文件，解析已有 Markdown 文件头部的 YAML 元数据。 |
| [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) | 构建采集、设置、定时监控和本地知识库界面。 |
| [Typer](https://github.com/fastapi/typer) | 定义命令行命令和参数。 |
| [Rich](https://github.com/Textualize/rich) | 在终端显示采集进度和统计信息。 |
| [PyInstaller](https://github.com/pyinstaller/pyinstaller) | 将 Python 程序和运行依赖打包为 Windows 桌面程序。 |

本地知识库通过 Python 标准库 `sqlite3` 调用 [SQLite FTS5](https://www.sqlite.org/fts5.html) 进行全文检索。64 位 SimHash 近似去重使用 `hashlib` 实现，博主 RSS 解析使用 `xml.etree.ElementTree`。
