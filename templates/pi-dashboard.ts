// Loaded by the dashboard with `pi -e`: its local model server as provider "dashboard" (dash/ext/ai.py agent_cmd).
// DASHBOARD_AI holds {url, id, name, ctx, model}; model ([pi] model and thinking in the config) goes over the defaults.
export default function (pi: any) {
  const m = JSON.parse(process.env.DASHBOARD_AI || "null");
  if (!m) return;
  pi.registerProvider("dashboard", {
    name: "dashboard",
    baseUrl: m.url,
    apiKey: "none",
    api: "openai-completions",
    models: [{
      id: m.id,
      name: m.name,
      reasoning: true,
      input: ["text"],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
      ...(m.ctx ? { contextWindow: m.ctx, maxTokens: Math.min(m.ctx, 32768) } : {}),
      ...(m.model || {}),
    }],
  });
}
