/** Presentation helpers keep unknown values and unavailable history distinct. */
export const METRICS = {
  impressions: ['曝光', 'count'], views: ['观看', 'count'], cover_ctr: ['封面点击率', 'percent'],
  likes: ['点赞', 'count'], comments: ['评论', 'count'], collects: ['收藏', 'count'],
  follows: ['笔记归因涨粉', 'count'], shares: ['分享', 'count'], avg_watch_seconds: ['人均观看时长', 'seconds'],
  followers: ['粉丝总数', 'count'], new_followers: ['新增关注', 'count'], unfollows: ['取消关注', 'count'],
  net_followers: ['净增关注', 'count'], profile_visitors: ['主页访客', 'count'], profile_visits: ['主页访问', 'count'],
};
export const POST_METRICS = ['impressions', 'views', 'cover_ctr', 'likes', 'comments', 'collects', 'follows', 'shares', 'avg_watch_seconds'];
export function metricValue(key, value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '未采集';
  const numeric = Number(value);
  if (METRICS[key]?.[1] === 'percent') return `${(numeric * 100).toFixed(1)}%`;
  return `${numeric.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}${METRICS[key]?.[1] === 'seconds' ? ' 秒' : ''}`;
}
export function timeLabel(value) {
  if (!value) return '未提供';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '时间未知';
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(value))) return String(value);
  return date.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
}
export function milestoneLabel(item) {
  return ({ pending: '尚未到观察窗口', missing: '该时点未采集', partial: '部分指标已记录', available: '已记录' })[item?.status] || '该时点未采集';
}
export function metricBasis(metric) {
  if (!metric) return '未采集';
  const cadence = ({ realtime: '实时更新', daily: '每日更新', unknown: '更新频率未知' })[metric.cadence] || '更新频率未知';
  const age = Number.isFinite(metric.age_hours) ? ` · 稿龄 ${metric.age_hours.toFixed(1)} 小时` : '';
  return `${cadence} · ${metric.as_of ? `截至 ${timeLabel(metric.as_of)}` : '统计截止时间未知'}${age}`;
}
export function syncLabel(sync = {}) {
  if (!sync.owner_id) return '先连接自己的账号。';
  if (!sync.dashboard_display_name || !sync.dashboard_account_number || sync.status === 'needs_binding') return '尚未确认创作者后台账号。';
  if (!sync.enabled) return '自动保存已暂停；已有记录会保留。';
  const labels = { ok: '本次数据已保存', requested: '已请求同步，等待在线扩展', never: '等待首次保存', running: '扩展正在读取后台', syncing: '扩展正在读取后台', success: '本次数据已保存', complete: '本次数据已保存', completed: '本次数据已保存', partial: '已保存部分数据，采集范围尚不完整', failed: '同步未完成', login_required: '请登录创作者后台后再同步', rate_limited: '平台访问受限，已暂停本次采集', queued: '等待在线扩展同步', pending: '等待在线扩展同步', idle: '等待下次每日同步' };
  return labels[sync.status] || (sync.due ? '等待在线扩展同步' : '等待下次每日同步');
}

export function coverageLabel(posts = []) {
  const known = posts.map((post) => post.published_at).filter((value) => value && Number.isFinite(new Date(value).getTime())).sort((a, b) => new Date(a) - new Date(b));
  const day = (value) => new Date(value).toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' });
  const range = known.length ? `覆盖 ${day(known[0])} 至 ${day(known.at(-1))} 发布的作品` : '发布日期尚未取得';
  const sources = [...new Set(posts.map((post) => ({ creator_export: '后台导出', creator_dashboard: '后台页面' })[post.source]).filter(Boolean))];
  const unknown = posts.length - known.length;
  return `${posts.length} 篇已保存后台记录。${range}${unknown ? `，另 ${unknown} 篇日期未知` : ''}。${sources.length ? `来源：${sources.join('、')}。` : ''}当前覆盖不代表账号全量。`;
}

export function conversionValue(result) {
  if (result?.status === 'pending') return '尚未到观察窗口';
  if (result?.status !== 'available' || result.per_1000 == null || !Number.isFinite(result.per_1000)) return '待核实';
  return result.per_1000.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}
export function conversionBasis(result) {
  if (result?.status !== 'available') return result?.reason || '尚无同次采集、截止时间一致的曝光与归因关注记录。';
  const age = Number.isFinite(result.age_hours) ? ` · 稿龄 ${result.age_hours.toFixed(1)} 小时` : '';
  return `${metricValue('follows', result.attributed_follows)} 个归因关注 / ${metricValue('impressions', result.impressions)} 次曝光 · 截至 ${timeLabel(result.as_of)}${age}`;
}
export function conversionSummaryValue(summary, key) {
  if (!summary?.valid_count || summary[key] == null || !Number.isFinite(summary[key])) return '待核实';
  return summary[key].toLocaleString('zh-CN', { maximumFractionDigits: 2 });
}

export function contentTypeLabel(value) {
  return ({ image: '图文', video: '视频', text: '文字' })[value] || '体裁未知';
}

export function comparisonRows(report, { topic = '', contentType = '', window = 'latest' } = {}) {
  const evidence = new Map((report?.posts || []).map((post) => [post.note_id, post]));
  const posts = Array.isArray(report?.comparison?.posts) ? report.comparison.posts : report?.posts || [];
  return posts.filter((post) => post.visibility !== 'private'
    && (!topic || post.topic === topic) && (!contentType || (post.content_type || 'unknown') === contentType))
    .map((post) => {
      const current = window === 'latest' || window === 'current';
      const milestone = post.milestones?.[window];
      return { post, metrics: current ? post.metrics || {} : milestone?.metrics || {},
        missing: current ? '未采集' : milestone?.status === 'pending' ? '尚未到观察窗口' : '该时点未采集',
        conversion: evidence.get(post.note_id)?.conversion?.[current ? 'current' : `d${window}`] };
    });
}

export function totalBasis(total) {
  if (!total) return '尚无记录';
  const time = total.as_of ? `截至 ${timeLabel(total.as_of)}`
    : total.mixed_cutoffs && (total.as_of_start || total.as_of_end) ? `截止不齐：${timeLabel(total.as_of_start)} 至 ${timeLabel(total.as_of_end)}` : '统计截止时间未对齐 / 未提供';
  return `${total.count || 0} 篇有值${total.missing_count ? ` · ${total.missing_count} 篇缺失` : ''} · ${time}`;
}

export function changeValue(key, metric) {
  if (!metric?.count || metric.delta == null || !Number.isFinite(metric.delta)) return '不可比';
  return `${metric.delta > 0 ? '+' : ''}${metricValue(key, metric.delta)}`;
}
