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
