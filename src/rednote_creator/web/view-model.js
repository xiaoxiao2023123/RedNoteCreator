/** Public links only: never turn imported text into an executable URL. */
export function publicXhsUrl(value) {
  try {
    const url = new URL(String(value || ""));
    if (url.protocol !== "https:" || !["xiaohongshu.com", "www.xiaohongshu.com"].includes(url.hostname) || url.username || url.password || url.port) return "";
    return url.href;
  } catch { return ""; }
}

export function ownerFromForm({ profileUrl, displayName, bio, goal }) {
  const safe = publicXhsUrl(profileUrl);
  const match = safe && new URL(safe).pathname.match(/^\/user\/profile\/([0-9a-f]{24})\/?$/i);
  if (!match) throw new Error("请填写小红书个人主页的完整链接，链接应包含 /user/profile/ 和 24 位账号 ID。数字小红书号不能代替主页链接。");
  return { creator_id: match[1], profile_url: safe, display_name: displayName.trim(), bio: bio.trim(), goal: goal.trim() };
}

export function taskSummary(tasks = []) {
  const waiting = tasks.filter((task) => task.status === "pending").length;
  const running = tasks.filter((task) => ["running", "claimed", "in_progress"].includes(task.status)).length;
  const failed = tasks.filter((task) => task.status === "failed");
  const completed = tasks.filter((task) => task.status === "completed").length;
  return { waiting, running, pending: waiting + running, failed: failed.length, completed, text: tasks.length ? `排队中 ${waiting} · 采集中 ${running} · 已完成 ${completed} · 失败 ${failed.length}` : "暂无发现任务。" };
}

export function peerEmptyMessage(tasks = [], hasOwner = false) {
  const state = taskSummary(tasks);
  if (state.running) return "扩展正在采集作品，结果返回后这里会自动更新，无需重复点击发现。展开任务明细可以查看当前进度。";
  if (state.waiting) return `已有 ${state.waiting} 个采集任务排队，尚未返回可比较的同行作品。无需重复点击发现；如果长时间没有变化，请打开扩展查看下次检查时间和后台错误。`;
  if (state.failed) return `有 ${state.failed} 个采集任务失败。展开任务明细查看具体原因，处理后可以重试失败任务。`;
  if (state.completed) return "采集任务已完成，但当前作品样本还不足以确认可比较的同行。你可以打开相关博主主页补充公开作品。";
  return hasOwner ? "还没有同行采集任务。可以开始发现，也可以打开相关博主主页补充公开作品。" : "先连接自己的账号并采集作品，才能根据你的内容寻找同类博主。";
}
