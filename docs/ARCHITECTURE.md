# 任务分解与完整链路

## 数据如何进入报告

```mermaid
flowchart TD
  A[Chrome 已登录的小红书网页] --> B[MAIN 世界读取页面已有状态]
  A --> C[隔离内容脚本读取可见主页/笔记/互动]
  B --> C
  C --> D[扩展后台校验来源并发送本机 API]
  D --> E[输入校验 + SQLite 按作品/事件 ID 合并]
  E --> F[账号定位与证据]
  F --> G[限量搜索和同行主页任务]
  G --> H[扩展后台页签逐个执行]
  H --> E
  E --> I[规则初筛 / 草稿建议 / 可见受众证据]
  I --> J[独立本机工作台]
  E --> K[代表性抽样: 自己3篇 + 同行2人各2篇]
  K --> L[有界详情任务 / 正文覆盖检查]
  L --> H
  K --> M[用户显式生成: 所选模型]
  M --> N[JSON与引用原文校验 / 本机报告缓存]
  N --> J
```

## 逐项验收

| 任务 | 实现 | 验收 |
| --- | --- | --- |
| 独立安装和存储 | pyproject、CLI、安装脚本、独立 extension | 无旧应用 imports、配置或数据库依赖；wheel 带静态页面 |
| 识别自己的账号和历史 | creator.ts + setup/ingest | 根据登录账号/「我」入口识别，不把访问的其他主页当自己；重复输入幂等 |
| 找同类创作者 | discover + queue + background | 关键词搜索、候选作者主页；限额、持久化节流、失败显式重试 |
| 比较定位与学习样本 | analysis.py | 共有主题/风格、差异、引用作品；区分弱标题重合，不把热门等同优质 |
| 少量正文研究 | sampling.py + detail 队列 | 最近/代表性选择；最多7篇；列表卡片不能冒充详情成功；身份必须匹配 |
| 自选模型 | llm.py + 模型设置页 | DeepSeek、OpenAI兼容、本机Ollama；密钥不回显、不跨地址继承；连接与余额可检查 |
| 具体内容与改稿 | research.py + research_schema.py | 逐篇解读、同行取舍、标题/开头/提纲/结尾、受众验证；引用必须存在于样本原文 |
| 指导未来发稿 | draft API + 工作台 | 草稿不发布，提供与已采集作品的联系和结构建议 |
| 最近作品受众 | report + interactions | 按真实发布时间排序；内容预期需求与已观察互动分开 |
| 互动者与时段 | creator.ts + audience analysis | ID 去重、评论需求、重复互动；未知时间不补造，不推断人口属性 |
| 数据保护与开源 | loopback guards + gitignore + MIT NOTICE | 恶意外域请求被拒、页面文本不执行、仓库不含真实数据 |

## 接口

`GET /api/health`、`GET /api/creator/state`、`GET /api/creator/report`。

`POST /api/creator/setup` 绑定账号；`ingest` 接收 profile/posts/interactions；`discover` 创建或重试任务；`draft` 分析 title/body。写请求需要 `X-RedNoteCreator: 1`。

扩展使用 `GET /api/tasks/next` 领取任务（该 GET 会变更状态，同样需要请求头），使用 `POST /api/tasks/result` 上报。终态重复回执幂等；回执先持久化再关页签。队列按 owner 隔离，迟到的旧账号结果不进入当前报告。

`GET/POST /api/creator/model-settings` 读取脱敏设置/保存配置；`POST model-test` 查询模型列表和 DeepSeek 余额。

`GET research-state` 返回所选样本、正文覆盖、生成状态/报告；`POST research-select` 接收 `{strategy:"representative"|"recent"}`，只切换样本；`POST research-prepare` 补读缺失正文；`POST research-run` 显式启动异步模型请求。上述路径均在 `/api/creator/` 下，并复用相同本机写保护。相同内容+模型地址/名称+提示词版本缓存，不因轮询产生模型请求。样本补读时固定集合和来源编号，具体改稿对象按补齐后的真实时间选择。内容变化时旧报告仍可查看，并标明过期；新分析必须再次点击生成。

新扩展以 `GET /api/tasks/next?capabilities=detail` 声明正文补读能力，旧扩展不会领到不支持的任务。详情回执要求唯一目标 note_id、creator_id 和 `detail_read=true`，列表摘要不能满足；后续摘要也不能抹掉已读正文。单日详情尝试上限 14 次，重试同样计数。

正常每日最多自身主页 1 个、搜索 3 个、同行主页 3 个逻辑任务；手动重试还受到每种任务类型每日 20 次上限约束。默认间隔 60 秒，遇风控冷却 1 小时，崩溃页签任务过期失败。所有数字是项目策略，平台规则和网页可用性可能变化。

## 选择与限制

使用 FastAPI、Pydantic、SQLite、HTTPX 和原生 JS/TS。模型请求使用单后台线程，无向量库、任务中间件或爬虫集群。线程使用冻结的证据包和模型配置；切换账号不混入旧报告，重启中的任务标失败且不自动重发。模型输入不含网页URL访问参数、Cookie或互动者明细；所有网页文本都作为不可信资料。模型结果做结构、作者/作品身份和逐字引文校验；推断本身仍需要人工判断。

小红书页面结构不是稳定 API。采集失败必须在任务和覆盖率中可见，不伪装成成功；刷新、重试需要仍在登录的 Chrome。不能由点赞行为获得对方私密后台、全部浏览记录或真实人口属性。同行信息来源只能记录作品中明确披露的证据。
