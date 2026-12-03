// Keep explicit user choices and cached-report compatibility separate from rendering.
export function isLegacyReport(report, job = {}, currentVersion = "7") {
  return Boolean(report?.legacy_format) || String(report?.prompt_version || job.prompt_version || "") !== String(currentVersion);
}

export function savedModelSelection(settings) {
  if (settings?.settings_saved !== true) return { provider: "", base_url: "", model: "" };
  return { provider: settings.provider || "", base_url: settings.base_url || "", model: settings.model || "" };
}

export function modelRequest(values, forCatalog = false) {
  const provider = String(values.provider || "").trim();
  const model = String(values.model || "").trim();
  if (!provider) throw new Error("请先选择模型服务。");
  if (!forCatalog && !model) throw new Error("请明确选择一个模型后再保存。");
  const payload = { provider, base_url: String(values.base_url || "").trim() };
  if (model) payload.model = model;
  const key = String(values.api_key || "").trim();
  if (key) payload.api_key = key;
  return payload;
}
