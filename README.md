# RedNoteCreator

独立运行的小红书创作者助手：少量阅读自己的作品和同行内容，理解定位、比较写法、改进下一篇。Python 本地服务 + Chrome 扩展 + 浏览器工作台，无需 OpenBiliClaw。采集与规则初筛不需要模型；深度分析可选择 DeepSeek、OpenAI 兼容接口或本机 Ollama。

## 能得到什么

| 任务 | 输出 | 依据和边界 |
| --- | --- | --- |
| 分析自己的历史作品 | 主题、表达形式、内容定位、引用作品 | 已采集标题、正文、标签；不是人格鉴定 |
| 找同主题博主 | 候选账号、相同点、差异、可学习作品 | 小红书网页搜索和作者主页；相似度不代表内容质量排名 |
| 改进下一篇稿件 | 主题契合度、结构和表达建议、参照作品 | 输入的草稿与已采集样本，不自动发布 |
| 复盘最近作品 | 内容可能满足的需求、可见互动及时间分布 | 预期受众与实际互动分开；缺日期时明确提示 |
| 了解互动者 | 可见昵称、自述、重复互动、评论需求 | 不获取用户私密后台，也不推断年龄、性别、收入等属性 |

**0.2 模型研究版**会具体分析每篇讲什么、如何组织内容、自己的长处与缺口、同行哪些做法值得借鉴，以及最近稿件的标题、开头、提纲、结尾和受众验证方法。引用须通过原文匹配；失败会明确提示，不悄悄用规则结果代替模型报告。没有 OCR、视频转写或曝光/完播数据，不能声称看过完整视频。

默认代表性抽样：自己最多 3 篇，保留最新已知时间作品，再兼顾主题差异与时间跨度；同行最多 2 个账号、每个 2 篇。也可选「最近发稿」。标题/标签近似去重只用于选样，不冒充语义理解；样本不能保证概括账号全部历史。仅对所选作品补读正文，不全量抓正文。补读期间固定样本；新发作品后点击「重新选样」。旧版未标记来源的正文会重新确认详情。

## 安装与启动

需要 Python 3.11+、Node.js 22.18+、npm 和 Chrome。macOS/Linux：

```bash
git clone https://github.com/xiaoxiao2023123/RedNoteCreator.git
cd RedNoteCreator
./scripts/install.sh
./scripts/start.sh
```

在 Chrome 打开 `chrome://extensions/`，开启开发者模式，点击「加载已解压的扩展程序」，选择本项目的 **extension** 文件夹。打开扩展弹窗，看到连接成功后点击「打开工作台」。工作台地址为 `http://127.0.0.1:18421/`。

1. 在同一个 Chrome 用户配置中登录小红书，打开左侧「我」。扩展识别已登录账号和可见作品。
2. 打开最近发布的笔记详情，使正文和准确发布时间进入分析。置顶作品不等于最新作品。
3. 工作台点击「发现同类博主」。扩展在后台逐个打开搜索/主页页签，读取后关闭；新任务至少间隔 60 秒。
4. 在「模型与深度研究」设置服务商、API 地址、模型名、API Key 并测试连接。DeepSeek 可显示实时余额；Ollama 需预先运行本机模型。API Key 只保存到本机，不回传到浏览器。
5. 选择代表性抽样或最近发稿，检查最多 7 篇样本，点击补读正文。缺正文会明确显示；失败后可以手动重试，遇风控会冷却。
6. 点击「发送所选正文并生成报告」。这一步把所选标题、正文、标签、创作目标发送到你选择的模型服务；没有自动付费调用。相同内容、模型和提示词复用已完成报告，失败不自动重试。
7. 按需查看可见互动和规则草稿建议。通知点赞识别仍是实验功能；无互动记录时，模型输出的是内容兴趣假设，不是实际点赞者画像。

服务需要保持运行；终端按 Ctrl+C 停止。后续只需运行 `./scripts/start.sh`。扩展可与其他扩展共存，使用独立端口、数据库、任务队列和设置。更新扩展后在扩展管理页点击刷新，再刷新小红书页面。

Windows 手动安装：`py -m venv .venv`，然后使用 `.venv\Scripts\python -m pip install -e .`，在 `extension` 中运行 `npm ci && npm run build`，最后 `.venv\Scripts\rednote-creator serve`。Chrome 加载步骤相同。

## 数据与请求范围

- 默认只监听 `127.0.0.1:18421`，工作台 API 有 Host、Origin 和写请求头校验。
- macOS 数据在 `~/Library/Application Support/RedNoteCreator/creator.db`；其他系统默认 `~/.local/share/RedNoteCreator/creator.db`。可用 `rednote-creator serve --data-dir PATH --port 18421` 更改目录和端口，同时更新扩展连接地址。
- 作品与报告保存在本机。只有显式生成报告时才向所选模型发送少量作品文本；不会发送 Cookie、网页访问令牌、互动用户明细或数据库，不内置分析遥测。扩展通过正常网页加载访问小红书。
- 模型设置保存在同一数据目录的 `model.json`，文件权限为 `0600`。云端只允许 HTTPS，本机 Ollama 仅允许回环地址；切换服务商或 API 地址不会沿用旧密钥。模型接口不跟随重定向。
- 每篇正文最多发送前 5000 字符，最多 7 篇，输出上限 6500 tokens；账单以服务商为准。连接测试只查询模型列表和支持的余额接口，不发送作品。模型错误、限流、余额不足和引用校验失败都可见。
- 扩展只申请小红书网页、本机 HTTP、storage 和 alarms 权限；不读取浏览器密码或 Cookie，不访问私信。
- 风控提示会让任务停止并冷却，不绕过验证码。任务预算是本项目的保守策略，不是小红书官方限额。
- 截止当前采集的内容不一定完整；真实互动时间未知时不以采集时间补造。公开自述仍是自述，不是经验证的人群属性。

## 代码框架

```text
extension/src/
  main.ts, page-state.ts    页面数据桥接
  creator.ts, content.ts    主页/笔记/可见互动采集
  background.ts            本机通信、采集任务、持久回执
src/rednote_creator/
  app.py, api.py, cli.py    本机服务、API 和入口
  models.py, database.py    校验与 SQLite 存储
  queue.py                 持久任务、节流与失败处理
  service.py               账号隔离、数据合并、报告组织
  analysis.py              定位、同行比较、草稿与受众证据
  sampling.py              少量抽样、日期跨度与标题近似去重
  llm.py                   本机模型设置、连接/余额、兼容接口
  research.py              正文补读、异步分析、报告缓存与隔离
  research_schema.py       报告结构、原文引用校验与研究提示词
  web/                     无前端框架的工作台
tests/                     服务/队列/边界测试
extension/tests/           采集与通信规则测试
```

详细链路见 [架构与任务验收](docs/ARCHITECTURE.md)，当前能力和已知限制见 [PROJECT_STATE.md](PROJECT_STATE.md)。

## 开发验证

```bash
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/pytest -q
.venv/bin/ruff check src tests
.venv/bin/mypy src/rednote_creator
cd extension
npm ci
npm test
npm run build
```

可选 UI smoke 使用合成数据和 Playwright：`npm ci`（项目根目录）、`npx playwright install chromium`，然后 `npm run test:ui`。打包：`.venv/bin/python -m build`；扩展：`cd extension && npm run package`（需要 zip 命令）。真实账号、截图、数据库和日志不得纳入仓库。

MIT 许可。部分创作者采集与分析逻辑源自 OpenBiliClaw，归属见 [NOTICE.md](NOTICE.md)；本项目独立运行，与小红书无隶属关系。
