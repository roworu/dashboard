// Loaded by the dashboard with `pi -e` in its agent tabs: its MCP servers for this session (the built-in one, tasks and
// notes, dash/mcp.py, and those added in the MCP view). --dashboard-mcp holds them as mcp.json entries: {name: {command, args}}.
// Nothing is saved to pi's own config.
export default function (pi: any) {
  pi.registerFlag("dashboard-mcp", { description: "MCP servers as JSON {name: {command, args}}", type: "string" });
  pi.on("session_start", () => {
    const s = pi.getFlag("dashboard-mcp");
    for (const [name, cfg] of Object.entries(s ? JSON.parse(s) : {}))
      pi.registerMcpServer(name, name !== "dashboard" ? cfg : {  // direct: six small tools the model should see without a search
        ...(cfg as object), exposure: "direct", description: "Tasks and knowledge base pages of this dashboard workspace" });
  });
}
