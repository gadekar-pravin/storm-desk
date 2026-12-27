// The small host page. It gives the Prefab app what an MCP Apps host gives: tool calls, messages and context.
// It has no design and no decisions of its own. Everything goes to studio.py, which decides what is allowed.
import { AppBridge, PostMessageTransport } from "@modelcontextprotocol/ext-apps/app-bridge";

const page = JSON.parse(document.getElementById("page").textContent); // {key, home}
const frame = document.getElementById("app");

async function ask(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Page-Key": page.key }, body: JSON.stringify(body) });
  const answer = await r.json().catch(() => ({ message: "Storm Desk did not respond. Check that it is still running." }));
  if (!r.ok) throw new Error(answer.message);
  return answer;
}

const bridge = new AppBridge(
  null, // no MCP client in the browser: the handlers below are ours, and no token ever reaches this page
  { name: "storm-desk", version: "1.0.0" },
  { serverTools: {}, message: { text: {} }, updateModelContext: { text: {} } },
  { hostContext: { theme: "light", platform: "web", displayMode: "fullscreen", availableDisplayModes: ["fullscreen"] } },
);
const refused = (e) => ({ isError: true, content: [{ type: "text", text: e.message }] });
bridge.oncalltool = (call) => ask("/ui/tool", { name: call.name, arguments: call.arguments ?? {} }).catch(refused);
bridge.onmessage = (m) => ask("/ui/message", { text: m.content.map((c) => c.text ?? "").join("\n") }).then(() => ({}));
bridge.onupdatemodelcontext = (c) => ask("/ui/context", { text: (c.content ?? []).map((x) => x.text ?? "").join("\n") }).then(() => ({}));
bridge.oninitialized = async () => {
  await bridge.sendToolInput({ arguments: {} });
  await bridge.sendToolResult(page.home);
  document.getElementById("wait").remove();
};

// Listen first, then load: the app may speak before its load event.
await bridge.connect(new PostMessageTransport(frame.contentWindow, frame.contentWindow));
frame.src = "/app";
