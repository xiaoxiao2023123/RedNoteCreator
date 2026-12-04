# 代码框架与阅读指南

RedNoteCreator 是独立的本机应用：Chrome 扩展负责读取网页，Python 服务负责保存和分析，网页工作台负责配置和展示。没有独立前端服务、向量库或云端数据库。

## 目录与职责

```text
RedNoteCreator/
├── extension/                     安装到 Chrome 的采集扩展
│   ├── manifest.json              权限、内容脚本和后台入口
│   ├── src/
│   │   ├── main.ts                读取页面已有状态的桥接入口
│   │   ├── page-state.ts          页面状态的安全转换
│   │   ├── content.ts             普通小红书页面的采集入口
│   │   ├── creator.ts             主页、笔记正文和可见互动解析
│   │   ├── dom.ts                 公共 DOM 解析工具
│   │   ├── search-response.ts     搜索结果与公开笔记记录转换
│   │   ├── detail-task.ts         详情任务目标核对
│   │   ├── background.ts          领取任务、调度页签、持久回执
│   │   ├── protocol.ts            扩展与本机服务的通信协议
│   │   ├── performance-content.ts 创作者后台分页采集入口
│   │   ├── performance-dom.ts     后台表格、分页等 DOM 操作
│   │   ├── performance.ts         后台指标与日期解析
│   │   └── performance-sync.ts    每日采集调度与未送达回执
│   ├── tests/                     合成页面与通信回归
│   └── scripts/                   构建、打包
├── src/rednote_creator/            Python 服务与工作台
│   ├── __init__.py                Python 版本的唯一来源
│   ├── cli.py                     命令行启动、端口和数据目录
│   ├── app.py                     组装服务、生命周期、本机访问保护
│   ├── api.py                     账号、采集、模型、报告接口
│   ├── performance_api.py         每日表现接口
│   ├── database.py                SQLite 连接与线程隔离
│   ├── models.py                  账号、作品、互动输入结构
│   ├── service.py                 账号绑定、数据合并、发现任务规划
│   ├── queue.py                   持久任务、节流、冷却与回执
│   ├── analysis.py                可解释的主题/表达规则、候选初筛
│   ├── activity.py                真实发布日期与近 30 天活跃证据
│   ├── sampling.py                最近五篇 + 标题分组代表作，改稿另取两篇
│   ├── positioning.py             核心定位、冻结发稿时间、来源有效性与同行检索计划
│   ├── peer_study.py              模型候选召回、正文复核和前两位公开表现解读
│   ├── llm.py                     个人模型设置、连接和模型请求
│   ├── automation.py              保存配置后的自动首轮状态机
│   ├── research.py                证据包、正文补读、异步报告与缓存
│   ├── research_schema.py         报告格式、提示词、引用与错误校验
│   ├── performance_models.py      指标、时间、身份与快照输入结构
│   ├── performance.py             每日保存、D1/D3/D7、三层表现统计
│   ├── performance_comparison.py  账号/主题合计、贡献及固定样本变化
│   ├── performance_periods.py     账号统计周期、作品发布区间和历史默认范围
│   ├── peer_comparison.py         同定位同行的公开指标与真实观察历史
│   ├── performance_conversion.py  同口径千曝光归因关注分析
│   └── web/
│       ├── index.html, studio.css 页面结构和样式
│       ├── api.js                 统一 HTTP 请求与超时处理
│       ├── studio.js              账号、采集、导入和草稿交互
│       ├── research.js            模型配置与研究报告展示
│       ├── performance.js         账号、主题、稿件、同行四个比较视图
│       └── *view-model.js         不依赖 DOM 的校验和展示规则
├── tests/                         Python 规则、接口、并发和状态回归
├── scripts/                       安装启动、纯逻辑与浏览器回归
├── docs/ARCHITECTURE.md            详细数据流、API 和口径
├── docs/ACCEPTANCE.md              历史需求与问题的验收账本
└── PROJECT_STATE.md               当前状态与明确限制
```

## 三条主链路

1. **作品与同行**：网页 → 扩展解析 → 本机 `ingest` → `service.py` 幂等保存 → `analysis.py` 生成主题与表达线索 → 限量搜索和主页任务 → 核实近期发布日期 → 模型判断是否真正可比。规则召回不等于同定位，更不等于优质排名。
2. **定位与改稿**：用户明确选择模型并保存自己的 Key → `automation.py` 安排一次首轮 → `sampling.py` 为定位选最近五篇及标题分组代表作，改稿另取最近两篇 → 扩展补正文 → `research.py` 冻结证据包 → `llm.py` 调用 → `research_schema.py` 校验 → 工作台展示。逐篇阅读是证据，综合定位才是主结论。
3. **发布复盘**：创作者后台可见数据 → 扩展分页读取 → 原始快照入库 → 按真实截止时间找 D1/D3/D7 → 账号总览、主题贡献与变化、稿件横比 → 同曝光档和同稿龄下比较涨粉效率。采集日不能替代指标截止日，账号净增不能替代单篇归因关注。

## 设计边界

- `analysis.py` 是本地规则初筛，`research.py` 是模型分析；页面分别标识，避免规则文案冒充深度结论。
- 模型输出格式由 `research_schema.py` 统一提供并验证。收益等可选字段显式定义；未知字段、错作者、虚构引文不会被静默忽略。
- 查询模型列表、保存配置、生成报告是三个不同操作。配置保存会验证可用性并安排首轮；重复保存、刷新和重启不会再次自动购买报告。
- 异步响应必须属于当前账号和当前请求代次，旧响应不能覆盖新页面。
- 浏览器采集和模型生成分开排队，错误必须显示；不能用空数据、示例或旧报告伪装本轮成功。
- 所有真实数据、个人模型配置、私有诊断文件留在用户数据目录。代码仓库只包含合成测试。

## 推荐阅读顺序

先读 `cli.py → app.py → api.py` 理解入口，再读 `service.py → sampling.py → research.py → research_schema.py` 理解内容分析；表现复盘从 `performance_api.py → performance.py → performance_comparison.py` 阅读，涨粉口径看 `performance_conversion.py`，同行公开表现看 `peer_comparison.py`。排查网页采集则从对应的 `content` 入口沿消息走到 `background.ts`。

修改功能时同时看对应测试，勿仅改提示词或页面：模型流程看 `test_llm.py/test_automation.py/test_research.py`，采集与数据合并看 `test_service.py` 和扩展测试，统计口径看 `test_performance*.py`，页面状态看 `scripts/check_research.cjs/check_ui.cjs`。
