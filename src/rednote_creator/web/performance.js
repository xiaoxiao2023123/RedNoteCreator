import { requestJson } from './api.js';
import { publicXhsUrl } from './view-model.js';
import { METRICS, POST_METRICS, metricValue, timeLabel, milestoneLabel, metricBasis, syncLabel, coverageLabel, conversionValue, conversionBasis, conversionSummaryValue, contentTypeLabel, comparisonRows, totalBasis, changeValue } from './performance-view-model.js';

const $ = (id) => document.getElementById(id);
const node = (tag, text = '', className = '') => {
  const element = document.createElement(tag); element.textContent = String(text ?? '');
  if (className) element.className = className;
  return element;
};
const items = (value) => Array.isArray(value) ? value : [];
const api = (path, body) => requestJson(`/creator/${path}`, body === undefined ? {} : { method: 'POST', body: JSON.stringify(body) });
let owner = null, report = null, epoch = 0, loading = false, bindingDirty = false, editingTopic = false;
let lastLoaded = 0, seenState = false, writing = false, accountSelectionKey = null, exposureBand = '';

function beginWrite() { epoch++; loading = false; writing = true; return epoch; }
function finishWrite(generation) { if (generation === epoch) writing = false; }
function feedback(text = '', error = false) {
  $('performance-feedback').textContent = text;
  $('performance-feedback').classList.toggle('error-text', error);
}
function failure(error) {
  const detail = error.details?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join('；');
  return error.name === 'AbortError' ? '本地服务响应超时，请刷新记录确认状态。' : error.message || '读取失败，请重试。';
}
function table(headers) {
  const wrap = node('div', '', 'performance-table-wrap'); wrap.tabIndex = 0;
  wrap.setAttribute('role', 'region'); wrap.setAttribute('aria-label', headers.join('、'));
  const grid = node('table', '', 'performance-table'); const head = node('thead'); const row = node('tr');
  headers.forEach((title) => { const cell = node('th', title); cell.scope = 'col'; row.append(cell); });
  head.append(row); const body = node('tbody'); grid.append(head, body); wrap.append(grid);
  return { wrap, body };
}
function metricCell(key, metric, missing = '未采集') {
  const cell = node('td'); cell.append(node('strong', metric ? metricValue(key, metric.value) : missing));
  if (metric) cell.append(node('small', metricBasis(metric)));
  return cell;
}
function link(post) {
  const url = publicXhsUrl(post?.url);
  const element = node(url ? 'a' : 'span', post?.title || post?.note_id || '稿件');
  if (url) { element.href = url; element.target = '_blank'; element.rel = 'noopener noreferrer'; }
  return element;
}
function renderAdvice(entries, target) {
  target.replaceChildren();
  if (!items(entries).length) { target.append(node('p', '当前证据不足，先保存后台数据并补足同龄观察窗口。', 'empty')); return; }
  for (const item of entries) {
    const card = node('article', '', 'suggestion');
    card.append(node('span', ({ publish: '发稿建议', revise: '改稿建议', collect: '补充证据' })[item.kind] || '复盘建议', 'label'), node('h3', item.title), node('p', item.reason), node('p', item.action));
    if (item.validation) card.append(node('p', `如何验证：${item.validation}`, 'subtle'));
    for (const evidence of items(item.evidence)) {
      const row = node('div', '', 'performance-evidence'); row.append(link(evidence));
      const metrics = Object.entries(evidence.metrics || {}).map(([key, value]) => `${METRICS[key]?.[0] || key} ${metricValue(key, value?.value ?? value)}`);
      row.append(node('small', `${metrics.join(' · ')}${evidence.as_of ? ` · 截至 ${timeLabel(evidence.as_of)}` : ''}`));
      card.append(row);
    }
    target.append(card);
  }
}
function conversionCell(result) {
  const cell = node('td'); cell.append(node('strong', conversionValue(result)), node('small', conversionBasis(result)));
  return cell;
}
function renderPost() {
  const post = items(report?.posts).find((item) => item.note_id === $('performance-post-select').value);
  const target = $('performance-post-content'); target.replaceChildren(); editingTopic = false;
  if (!post) { target.append(node('p', '还没有可分析的后台快照。同步后会显示稿件及其第 1、3、7 天记录。', 'empty')); return; }
  const heading = node('h3'); heading.append(link(post)); target.append(heading);
  target.append(node('p', `发布 ${timeLabel(post.published_at)} · ${({ image: '图文', video: '视频', text: '文字' })[post.content_type] || '体裁未知'} · 最近采集 ${timeLabel(post.observed_at)}（北京时间）`, 'subtle'));
  if (post.visibility && post.visibility !== 'public') target.append(node('p', `可见范围：${({ private: '仅自己可见', unknown: '尚未核实' })[post.visibility] || post.visibility}。`, 'subtle'));
  const topicForm = node('form', '', 'performance-topic-form');
  const label = node('label', `主题（${post.topic_source === 'manual' ? '已手动确认' : '规则初分，可修正'}）`);
  const input = node('input'); input.value = post.topic || ''; input.required = true; input.maxLength = 80; input.setAttribute('aria-label', '稿件主题');
  input.addEventListener('input', () => { editingTopic = true; }); label.append(input);
  const save = node('button', '保存主题', 'secondary'); save.type = 'submit'; topicForm.append(label, save); target.append(topicForm);
  topicForm.addEventListener('submit', async (event) => {
    event.preventDefault(); save.disabled = true; const generation = beginWrite();
    try { await api('performance-topic', { owner_id: owner?.creator_id, note_id: post.note_id, topic: input.value.trim() }); if (epoch !== generation) return; editingTopic = false; finishWrite(generation); await refresh(true); if (generation !== epoch) return; feedback('主题已保存，主题分组和建议已更新。'); }
    catch (error) { if (epoch === generation) feedback(failure(error), true); }
    finally { finishWrite(generation); save.disabled = false; }
  });
  const { wrap, body } = table(['指标', '最近记录', '第 1 天', '第 3 天', '第 7 天']);
  for (const key of POST_METRICS) {
    const row = node('tr'); const name = node('th', METRICS[key][0]); name.scope = 'row'; row.append(name, metricCell(key, post.metrics?.[key]));
    for (const day of ['1', '3', '7']) { const milestone = post.milestones?.[day]; row.append(metricCell(key, milestone?.metrics?.[key], milestone?.status === 'pending' ? milestoneLabel(milestone) : '该时点未采集')); }
    body.append(row);
  }
  const conversionRow = node('tr', '', 'performance-conversion-row');
  const conversionName = node('th', '千曝光归因关注'); conversionName.scope = 'row'; conversionName.append(node('small', '个 / 千次曝光'));
  conversionRow.append(conversionName, ...['current', 'd1', 'd3', 'd7'].map((window) => conversionCell(post.conversion?.[window]))); body.append(conversionRow);
  target.append(wrap, node('p', '千曝光关注仅使用同次采集、截止时间一致的曝光和归因涨粉。该行独立选择有效配对，以本格截止时间为准；不是账号净增，也不是去重访客转化率。', 'subtle'), node('p', '旧稿今天取得的是累计基线，不能回填过去第 1、3、7 天。', 'subtle'), node('p', '“第 N 天”使用统计截止时刻达到发稿后 N × 24 小时、且未超过下一整天的实际记录。查看每格稿龄；这是每日快照的近似同龄比较，不是精确第 24 / 72 / 168 小时。截止时间未知的指标不会硬填。', 'subtle'));
  const history = items(post.history);
  if (history.length) {
    const detail = node('details', '', 'group'); detail.append(node('summary', `查看每日快照（已保存 ${post.snapshot_count || history.length} 次采集）`));
    detail.addEventListener('toggle', () => {
      if (!detail.open || detail.dataset.rendered) return;
      detail.dataset.rendered = 'true';
      const historic = table(['实际采集时间', '观看', '收藏', '人均观看时长']);
      for (const record of history.slice(-30).reverse()) { const row = node('tr'); row.append(node('th', timeLabel(record.observed_at))); for (const key of ['views', 'collects', 'avg_watch_seconds']) row.append(metricCell(key, record.metrics?.[key])); historic.body.append(row); }
      detail.append(historic.wrap, node('p', '展示最近 30 个已采集日期各自最后一次记录。未采集的日期保持空缺，单元格注明指标截止时间。', 'subtle'));
    });
    target.append(detail);
  }
}
function renderConversions(target, horizon) {
  const conversion = report?.conversion || {};
  const window = ({ latest: 'current', '1': 'd1', '3': 'd3', '7': 'd7' })[horizon];
  const section = node('section', '', 'group performance-conversion'); section.id = 'performance-conversion';
  section.append(node('h3', '哪些主题更容易带来关注'), node('p', '千曝光归因关注 = 平台归因涨粉 ÷ 曝光 × 1000。仅纳入同次采集、截止时间相同的记录；图文与视频分别比较。', 'subtle'));
  const label = node('label', '比较相近曝光规模'); const select = node('select'); select.id = 'performance-exposure-band';
  const all = node('option', '全部曝光档位（仅描述）'); all.value = ''; select.append(all);
  for (const band of items(conversion.bands)) { const option = node('option', band.label); option.value = band.key; select.append(option); }
  if (!items(conversion.bands).some((band) => band.key === exposureBand)) exposureBand = '';
  select.value = exposureBand; label.append(select); section.append(label);
  select.addEventListener('change', () => { exposureBand = select.value; renderTopics(); });
  const strata = items(conversion.strata).filter((item) => item.window === window && item.exposure_band === exposureBand);
  const summaries = exposureBand ? strata.flatMap((item) => items(item.topics)) : items(conversion.topics).filter((item) => item.window === window);
  section.append(node('p', window === 'current' ? '当前是累计描述：各篇稿龄不同，不判断哪个主题更好。选择上方第 1、3、7 天，再选择曝光档位后，才检查可比样本。' : exposureBand ? `只有同体裁、同稿龄、同曝光档位中至少两个主题各有 ${conversion.minimum_posts || 3} 篇有效稿件，才给出下一步验证方向。` : '这里是同龄记录的描述汇总。选择曝光档位后，再比较相近规模的稿件。', 'subtle'));
  if (!summaries.length) section.append(node('p', '这个窗口或曝光档位尚无有效比较数据。未知截止时间不会被当成零转化。', 'empty'));
  else {
    const { wrap, body } = table(['主题 / 体裁', '有效 / 总样本', '加权千曝光关注', '单篇中位数', '未纳入的记录']);
    for (const summary of summaries) {
      const row = node('tr'); const title = node('th', summary.topic); title.scope = 'row'; title.append(node('small', ({ image: '图文', video: '视频', text: '文字' })[summary.content_type] || '体裁未知'));
      const weighted = node('td', conversionSummaryValue(summary, 'weighted_per_1000'));
      if (summary.valid_count) weighted.append(node('small', `${metricValue('follows', summary.attributed_follows)} 个归因关注 / ${metricValue('impressions', summary.impressions)} 次曝光`));
      row.append(title, node('td', `${summary.valid_count || 0} / ${summary.post_count || 0}`), weighted, node('td', conversionSummaryValue(summary, 'median_per_1000')));
      const excluded = node('td', `${summary.excluded_count || 0} 篇`);
      for (const reason of items(summary.excluded_reasons)) excluded.append(node('small', `${reason.label}：${reason.count} 篇`));
      row.append(excluded); body.append(row);
    }
    section.append(wrap, node('p', '加权值 = 有效稿件归因关注合计 ÷ 有效曝光合计 × 1000；单篇中位数反映典型稿件。每篇未纳入原因可能不止一项。', 'subtle'));
    for (const summary of summaries) if (summary.max_post_exposure_share) {
      const top = summary.max_post_exposure_share; const post = items(report?.posts).find((item) => item.note_id === top.note_id);
      const text = node('p', `${summary.topic}：单篇最高曝光贡献占有效曝光 ${metricValue('cover_ctr', top.share)}。`, 'subtle');
      if (post) text.append(link(post)); section.append(text);
    }
  }
  for (const stratum of strata) {
    const result = node('div', '', 'performance-conversion-result');
    result.append(node('strong', `${({ image: '图文', video: '视频', text: '文字' })[stratum.content_type] || '体裁未知'} · ${stratum.exposure_label}`), node('p', stratum.conclusion));
    if (stratum.status === 'candidate' && items(stratum.candidate_topics).length) result.append(node('p', `优先验证方向：${stratum.candidate_topics.join('、')}。这是观察到的差异，不证明主题本身导致涨粉。`, 'subtle'));
    section.append(result);
  }
  if (!exposureBand || !strata.length) section.append(node('p', '暂不对主题排名；先核实时间口径并积累相同窗口、相近曝光规模的样本。', 'subtle'));
  for (const limitation of items(conversion.limitations)) section.append(node('p', limitation, 'subtle'));
  target.append(section);
}
function renderChange(change, title) {
  const section = node('section', '', 'group'); section.append(node('h3', title));
  if (!change || change.status !== 'available') {
    section.append(node('p', change?.status === 'baseline' && change.from_day ? '已保存一份历史基线，可以查看累计贡献；尚无第二个真实观察日，不显示变化。' : '尚无两端截止时间可靠的固定样本，不计算变化。已有累计记录仍可分析。', 'subtle'));
    return section;
  }
  section.append(node('p', `${change.from_day || timeLabel(change.from_observed_at)} 至 ${change.to_day || timeLabel(change.to_observed_at)}：只比较两端都有记录、且指标截止时间确实前进的同一批稿件。新增采集覆盖不算增长。`, 'subtle'));
  const { wrap, body } = table(['指标', '前次累计', '后次累计', '观测变化', '固定样本 / 未纳入']);
  for (const [key, metric] of Object.entries(change.metrics || {})) {
    const row = node('tr'); const sample = node('td', `${metric.count || 0} 篇 / ${metric.excluded_count || 0} 篇`);
    if (metric.count) sample.append(node('small', `前次截止 ${timeLabel(metric.from_as_of_start)} 至 ${timeLabel(metric.from_as_of_end)}；后次截止 ${timeLabel(metric.to_as_of_start)} 至 ${timeLabel(metric.to_as_of_end)}`));
    const reasons = { missing_at_start: '缺少前次记录', missing_at_end: '缺少后次记录', unknown_cutoff: '截止时间未知', cutoff_not_advanced: '截止时间未前进' };
    for (const [code, count] of Object.entries(metric.excluded_reasons || {})) if (count) sample.append(node('small', `${reasons[code] || '未纳入'}：${count} 篇`));
    if (metric.mixed_cutoffs) sample.append(node('small', '各篇观察区间不完全一致，不是统一期间的账号增量'));
    if (metric.negative_changes) sample.append(node('small', `${metric.negative_changes} 篇出现回落，可能包含平台修正`));
    row.append(node('th', METRICS[key]?.[0] || key), node('td', metric.count ? metricValue(key, metric.before) : '不可比'), node('td', metric.count ? metricValue(key, metric.after) : '不可比'), node('td', changeValue(key, metric)), sample); body.append(row);
  }
  section.append(wrap); return section;
}
function renderComparison() {
  const topicSelect = $('performance-comparison-topic'); const selectedTopic = topicSelect.value;
  const allRows = comparisonRows(report);
  const topics = [...new Set(allRows.map(({ post }) => post.topic).filter(Boolean))];
  const all = node('option', '全部主题'); all.value = '';
  topicSelect.replaceChildren(all, ...topics.map((topic) => { const option = node('option', topic); option.value = topic; return option; }));
  if (topics.includes(selectedTopic)) topicSelect.value = selectedTopic;
  const window = $('performance-comparison-window').value;
  const rows = comparisonRows(report, { topic: topicSelect.value, contentType: $('performance-comparison-format').value, window });
  const target = $('performance-comparison-content'); target.replaceChildren();
  target.append(node('p', `${rows.length} 篇符合筛选。${window === 'latest' ? '比较现有累计记录，稿龄不同，只描述贡献，不作公平排名。' : `比较发布后第 ${window} 天的实际记录，缺失值保留；稿龄和截止时间以单篇证据为准。`}`, 'subtle'));
  if (!rows.length) { target.append(node('p', '当前筛选没有稿件。可调整主题或体裁；无需先做今天的同步。', 'empty')); return; }
  const { wrap, body } = table(['稿件 / 主题 / 体裁', '曝光', '观看', '收藏', '笔记归因关注', '千曝光归因关注', '证据']);
  for (const item of rows) {
    const row = node('tr'); const title = node('th'); title.scope = 'row'; title.append(link(item.post), node('small', `${item.post.topic || '主题待确认'} · ${contentTypeLabel(item.post.content_type)} · 发布 ${timeLabel(item.post.published_at)}`)); row.append(title);
    for (const key of ['impressions', 'views', 'collects', 'follows']) row.append(metricCell(key, item.metrics[key], item.missing));
    row.append(conversionCell(item.conversion));
    const detail = node('td'); const button = node('button', '查看证据', 'secondary'); button.type = 'button';
    button.addEventListener('click', () => { $('performance-post-select').value = item.post.note_id; $('performance-post-detail').open = true; renderPost(); });
    detail.append(button); row.append(detail); body.append(row);
  }
  target.append(wrap, node('p', '“笔记归因关注”是平台分配给这篇稿件的关注，不是账号净增。单篇完整指标、主题编辑和历史快照在下方证据中。', 'subtle'));
}
function renderTopics() {
  const target = $('performance-topic-content'); target.replaceChildren(); const horizon = $('performance-topic-window').value;
  const groups = items(report?.comparison?.topics);
  if (horizon === 'latest' && groups.length) {
    target.append(node('h3', '哪些主题贡献了现有表现'));
    const { wrap, body } = table(['主题 / 覆盖', '曝光合计 / 贡献', '观看合计 / 贡献', '收藏合计 / 贡献', '笔记归因关注合计 / 贡献']);
    for (const topic of groups) {
      const row = node('tr'); const name = node('th', topic.topic); name.scope = 'row'; name.append(node('small', `${topic.post_count} 篇 · ${items(topic.content_types).map(contentTypeLabel).join('、')}`)); row.append(name);
      for (const key of ['impressions', 'views', 'collects', 'follows']) {
        const total = topic.totals?.[key]; const cell = node('td', metricValue(key, total?.value));
        if (total?.share_of_account != null) cell.append(node('small', `占已覆盖账号 ${metricValue('cover_ctr', total.share_of_account)}`));
        cell.append(node('small', totalBasis(total))); row.append(cell);
      }
      body.append(row);
    }
    target.append(wrap, node('p', '贡献占比以本账号已采集的非私密稿件为分母；累计截止和稿龄不同，不把主题贡献直接解释为内容效果优劣。', 'subtle'));
    for (const topic of groups) target.append(renderChange(topic.change, `${topic.topic}：固定样本变化`));
  }
  const topics = items(report?.topics);
  if (topics.length) {
    const typical = horizon === 'latest' ? node('details', '', 'group') : node('section', '', 'group');
    typical.append(node(horizon === 'latest' ? 'summary' : 'h3', '按体裁看典型稿件表现'));
    const { wrap, body } = table(['主题 / 体裁', '稿件数', '观看中位数', '收藏中位数', '单篇人均时长中位数']);
    for (const topic of topics) {
      const slice = horizon === 'latest' ? topic : topic.milestones?.[horizon];
      const row = node('tr'); const name = node('th', topic.topic); name.scope = 'row'; name.append(node('small', contentTypeLabel(topic.content_type))); row.append(name, node('td', slice?.post_count ?? 0));
      for (const key of ['views', 'collects', 'avg_watch_seconds']) {
        const value = slice?.metrics?.[key]; const cell = node('td', value?.count ? metricValue(key, value.median) : '无该时点记录'); cell.append(node('small', `${value?.count || 0} 篇有此指标`)); row.append(cell);
      }
      body.append(row);
    }
    typical.append(wrap, node('p', '单篇中位数代表一篇典型稿件，不是所有观众的人均表现。', 'subtle')); target.append(typical);
  } else if (!groups.length) target.append(node('p', '尚无可分组的历史稿件记录。', 'empty'));
  renderConversions(target, horizon);
}
function renderAccount() {
  const target = $('performance-account-content'); target.replaceChildren();
  const officialAccount = report?.account || {}; const account = report?.comparison?.account;
  const totals = account?.totals || officialAccount.post_totals || {};
  target.append(node('h3', '已保存稿件的累计贡献'));
  target.append(node('p', `${account?.post_count ?? officialAccount.observed_post_count ?? 0} 篇已覆盖稿件 · ${account?.observation_days ?? officialAccount.snapshot_days ?? 0} 个真实观察日 · 最近观察 ${timeLabel(account?.last_observed_at || officialAccount.latest_observed_at)}。历史记录可以直接用于当前分析。`, 'subtle'));
  const overview = node('div', '', 'metrics performance-overview');
  for (const key of ['impressions', 'views', 'collects', 'follows']) {
    const metric = node('div', '', 'metric'); metric.append(node('strong', metricValue(key, totals[key]?.value)), node('span', `${METRICS[key][0]}合计`), node('small', `${totals[key]?.count || 0} 篇有记录`)); overview.append(metric);
  }
  target.append(overview, node('p', `这是已覆盖稿件的累计贡献，不是账号全量、去重访客或固定期间新增；笔记归因关注合计不等于账号净增。已排除 ${account?.private_posts_excluded ?? officialAccount.private_posts_excluded ?? 0} 篇仅自己可见稿件。`, 'subtle'));
  const totalDetails = node('details', '', 'group'); totalDetails.append(node('summary', '查看全部合计与统计截止'));
  const { wrap, body } = table(['指标', '已覆盖稿件合计', '样本与截止时间']);
  for (const [key, total] of Object.entries(totals)) { const row = node('tr'); row.append(node('th', METRICS[key]?.[0] || key), node('td', metricValue(key, total.value)), node('td', totalBasis(total))); body.append(row); }
  totalDetails.append(wrap); target.append(totalDetails, renderChange(account?.change, '同一批稿件的前后变化'));

  target.append(node('h3', '平台账号后台独立汇总', 'group'));
  if (!officialAccount.official_metrics) target.append(node('p', '尚未取得独立的账号后台汇总。上方已有稿件合计可以继续分析，不能代替账号净增关注或去重观众数。', 'empty'));
  else {
    const history = items(officialAccount.official_history);
    const official = history.find((item) => item.observed_at === accountSelectionKey) || officialAccount.official_metrics;
    if (history.length > 1) {
      const label = node('label', '查看账号历史汇总'); const select = node('select'); select.id = 'performance-account-history';
      for (const item of [...history].reverse()) { const option = node('option', `${timeLabel(item.observed_at)} 采集 · ${timeLabel(item.period_start)} 至 ${timeLabel(item.period_end)}`); option.value = item.observed_at; select.append(option); }
      select.value = official.observed_at;
      select.addEventListener('change', () => { accountSelectionKey = select.value; renderAccount(); }); label.append(select); target.append(label);
    }
    target.append(node('p', `采集 ${timeLabel(official.observed_at)}（北京时间） · 统计区间 ${timeLabel(official.period_start)} 至 ${timeLabel(official.period_end)}`, 'subtle'));
    const { wrap, body } = table(['账号指标', '平台汇总']);
    for (const [key, metric] of Object.entries(official.metrics || {})) { const row = node('tr'); row.append(node('th', METRICS[key]?.[0] || key), metricCell(key, metric)); body.append(row); }
    target.append(wrap, node('p', '平台账号汇总可能采用重叠的滚动周期，请按各条统计区间查看，不要相加。', 'subtle'));
  }
  target.append(node('p', '账号整体人均观看时长不平均各篇时长；没有匹配分母、统计期间和跨稿去重口径时保持未知。', 'subtle'));
}
function publicMetricCell(metric) {
  const cell = node('td', metricValue('likes', metric?.total));
  cell.append(node('small', `中位数 ${metricValue('likes', metric?.median)} · ${metric?.known_posts || 0} 篇已知`)); return cell;
}
function publicChange(change, label) {
  const section = node('div', '', 'performance-public-change'); section.append(node('strong', label));
  if (change?.status !== 'available') { section.append(node('p', '尚无两次真实观察的固定样本，不显示变化。', 'subtle')); return section; }
  section.append(node('p', `各稿真实首末观察内的公开变化合计；最早观察 ${timeLabel(change.from_observed_at)}，最晚观察 ${timeLabel(change.to_observed_at)}。`, 'subtle'));
  if (change.mixed_intervals) section.append(node('p', '各稿观察起止不同，这不是统一期间的账号增量，不能与另一账号按增量排名。', 'subtle'));
  for (const [key, metric] of Object.entries(change.metrics || {})) section.append(node('p', `${METRICS[key]?.[0] || key}：${metric.posts || 0} 篇，合计变化 ${metricValue(key, metric.total_delta)}，单篇变化中位数 ${metricValue(key, metric.median_delta)}`, 'subtle'));
  const evidence = node('details'); evidence.append(node('summary', '逐稿观察区间'));
  for (const interval of items(change.intervals)) evidence.append(node('p', `${interval.title || interval.note_id}：${timeLabel(interval.from_observed_at)} → ${timeLabel(interval.to_observed_at)}`, 'subtle'));
  section.append(evidence);
  return section;
}
function renderPeerComparison() {
  const target = $('performance-peer-content'); target.replaceChildren(); const comparison = report?.peer_comparison || {};
  target.append(node('h3', '与定位相近的账号对照公开表现'));
  target.append(node('p', comparison.scope_note || '仅比较公开可见的点赞、收藏和评论；没有同行的曝光、停留、涨粉或私密后台数据。', 'subtle'));
  if (comparison.period) target.append(node('p', `${comparison.period.label || '发布样本区间'}：${timeLabel(comparison.period.start)} 至 ${timeLabel(comparison.period.end)}`, 'subtle'));
  const confirmed = items(comparison.confirmed).filter((peer) => peer.relation === 'same_position');
  if (!confirmed.length) target.append(node('p', '本次尚无经当前账号报告确认的同定位同行。写法参考与未验证候选不进入表现比较；已有自己的数据仍可复盘。', 'empty'));
  for (const peer of confirmed) {
    const card = node('article', '', 'research-work'); card.append(node('h3', peer.display_name || peer.creator_id), node('span', '定位相近 · 公开样本对照', 'chip'), node('p', peer.reason));
    if (peer.sample_note) card.append(node('p', peer.sample_note, 'subtle'));
    if (!items(peer.strata).length) card.append(node('p', '尚无双方同体裁、同发布区间的公开样本，不硬凑比较。', 'empty'));
    for (const stratum of items(peer.strata)) {
      card.append(node('h4', `${contentTypeLabel(stratum.content_type)} · 同发布区间`));
      const { wrap, body } = table(['账号 / 已见稿件', '公开点赞合计', '公开收藏合计', '公开评论合计']);
      for (const [key, label] of [['own', '自己'], ['peer', peer.display_name || '同行']]) {
        const sample = stratum[key] || {}; const row = node('tr'); const name = node('th', label); name.scope = 'row'; name.append(node('small', `${sample.posts || 0} 篇已见作品`)); row.append(name);
        for (const metric of ['likes', 'collects', 'comments']) row.append(publicMetricCell(sample.metrics?.[metric])); body.append(row);
      }
      card.append(wrap);
      const changes = node('details', '', 'group'); changes.append(node('summary', '查看公开计数的两次观察变化'), publicChange(stratum.own_change, '自己'), publicChange(stratum.peer_change, peer.display_name || '同行')); card.append(changes);
    }
    target.append(card);
  }
  for (const [key, title] of [['writing_references', '仅作写法参考'], ['pending', '待验证候选'], ['excluded', '不宜比较的候选']]) {
    const peers = items(comparison[key]); if (!peers.length) continue;
    const detail = node('details', '', 'group'); detail.append(node('summary', `${title}（${key === 'pending' ? comparison.pending_count ?? peers.length : peers.length}）`));
    for (const peer of peers) detail.append(node('p', `${peer.display_name || peer.creator_id}：${peer.reason || '尚未获得本账号当前报告的同定位判断。'}`)); target.append(detail);
  }
  target.append(node('p', '公开互动受到稿龄、样本覆盖和推荐流量影响，不代表账号完整表现，也不形成质量排名。', 'subtle'));
  for (const limitation of items(comparison.limitations)) target.append(node('p', limitation, 'subtle'));
}
function render(data) {
  report = data; const sync = data.sync || {}; const posts = items(data.posts);
  $('performance-sync-status').textContent = `${syncLabel(sync)}${sync.last_success_at ? ` · 最近成功 ${timeLabel(sync.last_success_at)}` : ''}${sync.next_attempt_at ? ` · 下次尝试 ${timeLabel(sync.next_attempt_at)}` : ''}${sync.error ? ` · ${sync.error}` : ''}`;
  $('performance-auto').checked = Boolean(sync.enabled); $('performance-auto').disabled = !owner;
  $('performance-sync').disabled = !owner || !sync.enabled || (!sync.dashboard_display_name || !sync.dashboard_account_number) || ['running', 'syncing'].includes(sync.status);
  $('performance-bind').disabled = !owner;
  if (!bindingDirty) { $('performance-dashboard-name').value = sync.dashboard_display_name || ''; $('performance-account-number').value = sync.dashboard_account_number || ''; }
  $('performance-owner-name').textContent = owner?.display_name || owner?.creator_id || '尚未连接';
  if (!sync.dashboard_display_name || !sync.dashboard_account_number) $('performance-binding').open = true;
  const selected = $('performance-post-select').value;
  $('performance-post-select').replaceChildren(...posts.map((post) => { const option = node('option', post.title || post.note_id); option.value = post.note_id; return option; }));
  if (posts.some((post) => post.note_id === selected)) $('performance-post-select').value = selected;
  if (!posts.length) { const option = node('option', '等待后台数据'); option.value = ''; $('performance-post-select').append(option); }
  $('performance-summary').textContent = coverageLabel(posts);
  if (!editingTopic) renderPost(); renderComparison(); renderTopics(); renderAccount(); renderPeerComparison(); renderAdvice(data.advice, $('performance-advice'));
  $('performance-limitations').replaceChildren(...items(data.limitations).map((text) => node('p', text, 'subtle')));
  if (data.comparison?.basis) $('performance-limitations').prepend(node('p', data.comparison.basis, 'subtle'));
  if (data.milestone_basis) $('performance-limitations').prepend(node('p', typeof data.milestone_basis === 'string' ? data.milestone_basis : '第 1、3、7 天按指标实际截止时间匹配，采集时间不代替统计时间。', 'subtle'));
}
async function refresh(force = false) {
  if (!owner || loading || writing || (!force && Date.now() - lastLoaded < 15000)) return;
  loading = true; const generation = epoch; const identity = owner.creator_id;
  try {
    const data = await api('performance');
    if (generation !== epoch || data.owner_id !== identity || (data.peer_comparison?.owner_id != null && data.peer_comparison.owner_id !== identity)) return;
    lastLoaded = Date.now(); render(data);
  } catch (error) { if (generation === epoch) feedback(failure(error), true); }
  finally { if (generation === epoch) loading = false; }
}
function changeView(view) {
  for (const button of document.querySelectorAll('.performance-tabs [role=tab]')) {
    const selected = button.dataset.view === view; button.setAttribute('aria-selected', String(selected)); button.tabIndex = selected ? 0 : -1;
    $(`performance-${button.dataset.view}`).hidden = !selected;
  }
}
for (const button of document.querySelectorAll('.performance-tabs [role=tab]')) {
  button.addEventListener('click', () => changeView(button.dataset.view));
  button.addEventListener('keydown', (event) => {
    const tabs = [...document.querySelectorAll('.performance-tabs [role=tab]')]; const index = tabs.indexOf(button);
    let next = null;
    if (event.key === 'ArrowRight') next = tabs[(index + 1) % tabs.length];
    if (event.key === 'ArrowLeft') next = tabs[(index + tabs.length - 1) % tabs.length];
    if (event.key === 'Home') next = tabs[0]; if (event.key === 'End') next = tabs.at(-1);
    if (next) { event.preventDefault(); changeView(next.dataset.view); next.focus(); }
  });
}
$('performance-post-select').addEventListener('change', renderPost);
$('performance-topic-window').addEventListener('change', renderTopics);
for (const id of ['performance-comparison-topic', 'performance-comparison-format', 'performance-comparison-window']) $(id).addEventListener('change', renderComparison);
$('performance-refresh').addEventListener('click', () => { feedback(''); void refresh(true); });
$('performance-dashboard-name').addEventListener('input', () => { bindingDirty = true; });
$('performance-account-number').addEventListener('input', () => { bindingDirty = true; });
$('performance-binding-form').addEventListener('submit', async (event) => {
  event.preventDefault(); const generation = beginWrite(); const button = $('performance-bind'); button.disabled = true;
  try {
    await api('performance-settings', { owner_id: owner?.creator_id, dashboard_display_name: $('performance-dashboard-name').value.trim(), dashboard_account_number: $('performance-account-number').value.trim(), enabled: $('performance-auto').checked });
    if (generation !== epoch) return;
    bindingDirty = false; $('performance-binding-confirm').checked = false; $('performance-binding').open = false;
    finishWrite(generation); await refresh(true); if (generation !== epoch) return; feedback('后台账号已确认，在线扩展会按计划保存数据。');
  } catch (error) { if (generation === epoch) feedback(failure(error), true); }
  finally { finishWrite(generation); if (generation === epoch) button.disabled = !owner; }
});
$('performance-auto').addEventListener('change', async () => {
  const generation = beginWrite(); const checkbox = $('performance-auto'); const enabled = checkbox.checked; checkbox.disabled = true;
  try { await api('performance-settings', { owner_id: owner?.creator_id, enabled }); if (generation !== epoch) return; finishWrite(generation); await refresh(true); if (generation !== epoch) return; feedback(enabled ? '每日保存已开启。电脑离线期间不会生成虚假历史记录。' : '每日保存已暂停。'); }
  catch (error) { if (generation === epoch) { checkbox.checked = !enabled; feedback(failure(error), true); } }
  finally { finishWrite(generation); if (generation === epoch) checkbox.disabled = !owner; }
});
$('performance-sync').addEventListener('click', async () => {
  const generation = beginWrite(); const button = $('performance-sync'); button.disabled = true;
  try { await api('performance-request-sync', { owner_id: owner?.creator_id }); if (generation !== epoch) return; finishWrite(generation); await refresh(true); if (generation !== epoch) return; feedback('已请求同步。保持 Chrome、扩展与本机服务在线，后台需要处于登录状态。'); }
  catch (error) { if (generation === epoch) feedback(failure(error), true); }
  finally { finishWrite(generation); if (generation === epoch) button.disabled = !report?.sync?.enabled || !report?.sync?.dashboard_display_name || !report?.sync?.dashboard_account_number; }
});
window.addEventListener('rnc:state', (event) => {
  const current = event.detail?.owner || null;
  if (!seenState || current?.creator_id !== owner?.creator_id) {
    seenState = true;
    epoch++; loading = false; writing = false; accountSelectionKey = null; exposureBand = ''; lastLoaded = 0; bindingDirty = false; editingTopic = false; report = null; owner = current;
    feedback(''); $('performance-binding-confirm').checked = false;
    $('performance-comparison-topic').value = ''; $('performance-comparison-format').value = ''; $('performance-comparison-window').value = 'latest';
    $('performance-topic-window').value = 'latest'; $('performance-post-detail').open = false; changeView('account');
    render({ owner_id: current?.creator_id, sync: { owner_id: current?.creator_id, enabled: true }, posts: [] });
  } else owner = current;
  void refresh();
});
setInterval(() => { if (!document.hidden) void refresh(); }, 15000);
