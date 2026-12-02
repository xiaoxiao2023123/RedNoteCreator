/** The workspace talks only to its own local server; it has no cloud client. */
export async function requestJson(path, { method = "GET", body } = {}) {
  if (!/^\/creator\/[a-z-]+$/.test(path)) throw new TypeError("Invalid workspace API path");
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
