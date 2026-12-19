# CSDN 采集清洗工具

输入关键词或粘贴一篇 CSDN 博客链接，将可完整阅读的文章保存为 UTF-8 Markdown。程序会清理代码行号和复制按钮，保留代码块与 KaTeX 公式，并把正文图片下载到文章旁边，方便在 Obsidian 中离线阅读。

**Windows 64 位** · **Python 3.12** · **桌面 GUI / 命令行** · **PyInstaller 打包**

[快速开始](#快速开始) · [导入会话](#导入浏览器会话) · [图片与配置](#图片与高级设置) · [命令行](#命令行) · [常见问题](#常见问题)

## 快速开始

已有 Windows 程序包时，先完整解压，再双击 `csdn-collector.exe`。请保留同级的 `_internal` 目录。运行打包版无需安装 Python。

从 GitHub 克隆或下载源码时，需要 **64 位 Python 3.12**，安装时保留 Tcl/Tk 组件。以下命令在 Windows PowerShell 中运行，已在 Python 3.12.10 和 Tk 8.6 环境验证。

```powershell
git clone https://github.com/yelpchen/csdn-colletor.git
Set-Location .\csdn-colletor
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe entry.py
```

如果已经下载并解压源码，直接在包含 `entry.py` 的目录打开 PowerShell，从创建虚拟环境那行开始即可。依赖通过预编译 wheel 安装，无需本地 C/C++ 编译器。

### 保存第一篇文章

1. 在 **搜索与采集** 中输入 `脑电信号处理`，选择数量 `3` 和 **综合推荐**。也可以直接粘贴单篇链接，例如 `https://blog.csdn.net/weixin_30899023/article/details/172219478`。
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

重新打包前，脚本会临时移出目标目录中已有的 `session.json`、`config.yaml` 和 `output\`，结束时尝试恢复。若恢复失败，请根据控制台提示检查 `.collector-backup-` 开头的备份目录。分发程序时可使用 `build\desktop-stage\csdn-collector\` 中的构建副本，发布前确认其中没有个人会话或采集结果。

## 常见问题

| 现象或日志 | 处理方式 |
| --- | --- |
| HTTP 401、403、521 或安全验证页 | 在浏览器中正常完成验证，重新导入文章主请求，再点击 **继续采集**。程序会按当前条件重新查询。 |
| `FOLLOW_REQUIRED`、`LOGIN_REQUIRED`、`VIP_PAYWALL` | 当前只能读取部分正文，程序已跳过。请在浏览器确认本人是否具备完整阅读权限。 |
| `CLIPPED_UNKNOWN` | 检测到截断标记或阅读遮罩。请先在浏览器核对原文是否完整。 |
| 已导入会话，命令行仍提示验证 | 检查是否只在打包版中导入过会话。命令行使用源码根目录的 `session.json`，可通过源码版 GUI 导入。 |
| 文章已保存但缺少图片 | 查看日志是否出现图片下载警告，确认已开启下载图片。对本地已有文章还需开启覆盖重采。 |

请仅保存有权访问和使用的内容，遵守站点规则、作者授权和访问频率限制。
