/** The workspace talks only to its own local server; it has no cloud client. */
function performanceQuery(path, method) {
  if (method !== "GET" || !path.startsWith("/creator/performance?")) return false;
  const query = new URLSearchParams(path.slice("/creator/performance?".length));
  if ([...query].length !== 2 || !query.has("period_start") || !query.has("period_end")) return false;
  const start = query.get("period_start"), end = query.get("period_end");
  const validDate = (value) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith("0000")) return false;
    const date = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
  };
  return validDate(start) && validDate(end) && start <= end;
}
export async function requestJson(path, { method = "GET", body } = {}) {
  if (typeof path !== "string" || (!/^\/creator\/[a-z-]+$/.test(path) && !performanceQuery(path, method))) throw new TypeError("Invalid workspace API path");
  const controller = new AbortController();
  const connectionCheck = method === "POST" && /^\/creator\/model-(settings|catalog|test)$/.test(path);
  const timeout = setTimeout(() => controller.abort(), connectionCheck ? 90000 : 20000);
  try {
    const response = await fetch(`/api${path}`, {
      method,
      body,
      mode: "same-origin",
      credentials: "omit",
      cache: "no-store",
      headers: method === "GET" ? {} : {
        "Content-Type": "application/json",
        "X-RedNoteCreator": "1",
      },
      signal: controller.signal,
    });
    if (!response.ok) {
      const error = new Error(`本地服务返回 ${response.status}`);
      error.status = response.status;
      try { error.details = await response.json(); } catch { error.details = null; }
      throw error;
    }
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}
