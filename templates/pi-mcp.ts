// Loaded by the dashboard with `pi -e` in its agent tabs: its MCP server (tasks and notes, dash/mcp.py) for this session.
// --dashboard-mcp holds the server as an mcp.json entry: {command, args}. Nothing is saved to pi's own config.
export default function (pi: any) {
  pi.registerFlag("dashboard-mcp", { description: "dashboard MCP server as JSON {command, args}", type: "string" });
  pi.on("session_start", () => {
    const s = pi.getFlag("dashboard-mcp");
    if (s) pi.registerMcpServer("dashboard", {  // direct: six small tools the model should see without a search
      ...JSON.parse(s), exposure: "direct", description: "Tasks and knowledge base pages of this dashboard workspace" });
  });
}
