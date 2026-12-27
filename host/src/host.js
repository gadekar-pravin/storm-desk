// The page on this computer. Everything goes to studio.py, which decides what is allowed.
import { open } from "./page.js";

const page = JSON.parse(document.getElementById("page").textContent); // {key, home}

async function ask(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Page-Key": page.key }, body: JSON.stringify(body) });
  const answer = await r.json().catch(() => ({ message: "Storm Desk did not respond. Check that it is still running." }));
  if (!r.ok) throw new Error(answer.message);
  return answer;
}

await open(page.home, ask);
