# RedNoteCreator

独立运行的小红书创作者助手：从作品证据出发，理解定位、研究同类博主、改进草稿、查看可见互动。Python 本地服务 + Chrome 扩展 + 浏览器工作台，不需要 OpenBiliClaw 或模型 API Key。

## 能得到什么

| 任务 | 输出 | 依据和边界 |
| --- | --- | --- |
| 分析自己的历史作品 | 主题、表达形式、内容定位、引用作品 | 已采集标题、正文、标签；不是人格鉴定 |
| 找同主题博主 | 候选账号、相同点、差异、可学习作品 | 小红书网页搜索和作者主页；相似度不代表内容质量排名 |
| 改进下一篇稿件 | 主题契合度、结构和表达建议、参照作品 | 输入的草稿与已采集样本，不自动发布 |
| 复盘最近作品 | 内容可能满足的需求、可见互动及时间分布 | 预期受众与实际互动分开；缺日期时明确提示 |
| 了解互动者 | 可见昵称、自述、重复互动、评论需求 | 不获取用户私密后台，也不推断年龄、性别、收入等属性 |

当前是可运行的 **0.1 本地规则版**，使用透明的主题词和表达规则，尚未接入 LLM、OCR、视频转写或创作者后台曝光/完播数据。信息来源只保留已看到的作品证据，不猜测博主未披露的来源。新装后需要登录小红书并打开自己的主页、作品和通知页；安装本身不会自动拥有全部历史。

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
3. 工作台点击「发现同行 / 重试失败任务」。扩展在后台逐个打开小红书搜索/主页页签，读取后关闭；新任务至少间隔 60 秒。
4. 按需打开通知页和笔记评论区域，采集网页实际可见的互动。点赞通知识别是实验功能；没有样本时不会生成虚构受众。
5. 在工作台输入未发布的标题和正文，查看建议。每条可追溯结论尽可能附作品链接。

服务需要保持运行；终端按 Ctrl+C 停止。后续只需运行 `./scripts/start.sh`。扩展可与其他扩展共存，使用独立端口、数据库、任务队列和设置。更新扩展后在扩展管理页点击刷新，再刷新小红书页面。

Windows 手动安装：`py -m venv .venv`，然后使用 `.venv\Scripts\python -m pip install -e .`，在 `extension` 中运行 `npm ci && npm run build`，最后 `.venv\Scripts\rednote-creator serve`。Chrome 加载步骤相同。

## 数据与请求范围

- 默认只监听 `127.0.0.1:18421`，工作台 API 有 Host、Origin 和写请求头校验。
- macOS 数据在 `~/Library/Application Support/RedNoteCreator/creator.db`；其他系统默认 `~/.local/share/RedNoteCreator/creator.db`。可用 `rednote-creator serve --data-dir PATH --port 18421` 更改目录和端口，同时更新扩展连接地址。
- 数据保存在本机；不上传给模型或本项目维护者，不内置分析遥测。扩展通过正常的小红书网页加载访问平台，平台会收到这些浏览请求。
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
