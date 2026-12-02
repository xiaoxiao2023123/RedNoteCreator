# 任务分解与完整链路

## 数据如何进入报告

```mermaid
flowchart TD
  A[Chrome 已登录的小红书网页] --> B[MAIN 世界读取页面已有状态]
  A --> C[隔离内容脚本读取可见主页/笔记/互动]
  B --> C
  C --> D[扩展后台校验来源并发送本机 API]
  D --> E[模型校验 + SQLite 按作品/事件 ID 合并]
  E --> F[账号定位与证据]
  F --> G[限量搜索和同行主页任务]
  G --> H[扩展后台页签逐个执行]
  H --> E
  E --> I[同行比较 / 草稿建议 / 受众证据]
  I --> J[独立本机工作台]
```

## 逐项验收

| 任务 | 实现 | 验收 |
| --- | --- | --- |
| 独立安装和存储 | pyproject、CLI、安装脚本、独立 extension | 无旧应用 imports、配置或数据库依赖；wheel 带静态页面 |
| 识别自己的账号和历史 | creator.ts + setup/ingest | 根据登录账号/「我」入口识别，不把访问的其他主页当自己；重复输入幂等 |
| 找同类创作者 | discover + queue + background | 关键词搜索、候选作者主页；限额、持久化节流、失败显式重试 |
| 比较定位与学习样本 | analysis.py | 共有主题/风格、差异、引用作品；区分弱标题重合，不把热门等同优质 |
| 指导未来发稿 | draft API + 工作台 | 草稿不发布，提供与已采集作品的联系和结构建议 |
| 最近作品受众 | report + interactions | 按真实发布时间排序；内容预期需求与已观察互动分开 |
| 互动者与时段 | creator.ts + audience analysis | ID 去重、评论需求、重复互动；未知时间不补造，不推断人口属性 |
| 数据保护与开源 | loopback guards + gitignore + MIT NOTICE | 恶意外域请求被拒、页面文本不执行、仓库不含真实数据 |

## 接口

`GET /api/health`、`GET /api/creator/state`、`GET /api/creator/report`。

`POST /api/creator/setup` 绑定账号；`ingest` 接收 profile/posts/interactions；`discover` 创建或重试任务；`draft` 分析 title/body。写请求需要 `X-RedNoteCreator: 1`。

扩展使用 `GET /api/tasks/next` 领取任务（该 GET 会变更状态，同样需要请求头），使用 `POST /api/tasks/result` 上报。终态重复回执幂等；回执先持久化再关页签。队列按 owner 隔离，迟到的旧账号结果不进入当前报告。

正常每日最多自身主页 1 个、搜索 3 个、同行主页 3 个逻辑任务；手动重试还受到每种任务类型每日 20 次上限约束。默认间隔 60 秒，遇风控冷却 1 小时，崩溃页签任务过期失败。所有数字是项目策略，平台规则和网页可用性可能变化。

## 选择与限制

只使用 FastAPI、Pydantic、SQLite 和原生 JS/TS，避免在第一版引入模型服务、向量库、前端框架或爬虫集群。规则结果可复现，易于检查和替换；代价是泛化能力有限，无法真正理解视频画面、语音和完整语义。

小红书页面结构不是稳定 API。采集失败必须在任务和覆盖率中可见，不伪装成成功；刷新、重试需要仍在登录的 Chrome。不能由点赞行为获得对方私密后台、全部浏览记录或真实人口属性。同行信息来源只能记录作品中明确披露的证据。
