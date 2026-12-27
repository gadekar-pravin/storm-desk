// The small host page. It gives the Prefab app what an MCP Apps host gives: tool calls, messages and context.
// It has no design and no decisions of its own. `ask(path, body)` answers: studio.py on this computer, or a recording on the web.
import { AppBridge, PostMessageTransport } from "@modelcontextprotocol/ext-apps/app-bridge";

// The app is in a sandbox and cannot open a new tab itself. It may ask for one of `links`, and for no other address.
export async function open(home, ask, links = []) {
  const frame = document.getElementById("app");
  const bridge = new AppBridge(
    null, // no MCP client in the browser: the handlers below are ours, and no token ever reaches this page
    { name: "storm-desk", version: "1.0.0" },
    { serverTools: {}, message: { text: {} }, updateModelContext: { text: {} }, ...(links.length && { openLinks: {} }) },
    { hostContext: { theme: "light", platform: "web", displayMode: "fullscreen", availableDisplayModes: ["fullscreen"] } },
  );
  // What the page shows, as studio.py calls it. It goes back with each request, so that a click in a tab that is behind is noticed.
  let where = null;
  let last = -1; // answers can overtake each other
  const seen = (r) => {
    const desk = r.structuredContent?.desk;
    if (desk && desk.event >= last) [where, last] = [desk.where, desk.event];
    return r;
  };
  const refused = (e) => ({ isError: true, content: [{ type: "text", text: e.message }] });
  bridge.oncalltool = (call) => ask("/ui/tool", { name: call.name, arguments: call.arguments ?? {} }).then(seen).catch(refused);
  bridge.onmessage = (m) => ask("/ui/message", { where, text: m.content.map((c) => c.text ?? "").join("\n") }).then(() => ({}));
  bridge.onupdatemodelcontext = (c) => ask("/ui/context", { where, text: (c.content ?? []).map((x) => x.text ?? "").join("\n") }).then(() => ({}));
  bridge.onopenlink = async ({ url }) => {
    const tab = links.includes(url) && window.open(url, "_blank");
    if (!tab) return { isError: true };
    tab.opener = null; // the new page gets no way back to this one
    return {};
  };
  bridge.oninitialized = async () => {
    await bridge.sendToolInput({ arguments: {} });
    await bridge.sendToolResult(home);
    document.getElementById("wait").remove();
  };

  // Listen first, then load: the app may speak before its load event.
  await bridge.connect(new PostMessageTransport(frame.contentWindow, frame.contentWindow));
  frame.src = "/app";
}
