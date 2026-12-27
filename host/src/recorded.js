// The page on the web. There is no server behind it: publish.py recorded every answer, and this file gives them back at the right time.
// A click that was not recorded gets the sentence that says so.
import { open } from "./page.js";

const load = (path) => fetch(path).then((r) => (r.ok ? r.json() : Promise.reject(new Error("Part of the recording failed to load. Reload the page."))));
const site = await load("/site.json").catch((e) => {
  document.getElementById("wait").textContent = e.message;
  throw e;
});
const start = { main: null, desk: site.first };

// The page keeps what was typed or selected under the id of the incident. So each run gets an id of its own, as in the real app.
// Not with crypto.randomUUID: browsers have it only on https pages.
let renew = (value) => value;
const fresh = (id) => {
  const [old, now] = [id.slice(-8), Math.random().toString(16).slice(2, 10).padEnd(8, "0")];
  return (value) => JSON.parse(JSON.stringify(value).replaceAll(old, now));
};
const kept = new Map();
const get = (name) => {
  if (!kept.has(name)) kept.set(name, load(`/data/${name}.json`).catch((e) => (kept.delete(name), Promise.reject(e)))); // tried again at the next look
  return kept.get(name).then(renew);
};
// An answer that comes late must still fit: the day or the run may have changed while it was on its way.
async function current(find) {
  for (;;) {
    const name = find();
    if (!name) throw new Error(site.refused);
    const value = await get(name);
    if (find() === name) return value;
  }
}

let film = null; // the scenes of the run that plays
let at = null; // the scene: what follows after one click
let began = 0;
let pace = 1;
let shown = null; // the picture that was sent last, and its number for the page
let event = 0;

// As key() in publish.py.
const key = (name, args) => {
  const names = Object.keys(args).filter((k) => k !== "reason" && k !== "fast");
  return `${name} ${JSON.stringify(Object.fromEntries(names.sort().map((k) => [k, args[k]])))}`;
};
const frame = () => {
  if (at === null) return start;
  const passed = ((performance.now() - began) / 1000) * pace;
  return film[at].frames.findLast((f) => f.t <= passed);
};
const home = () => ([film, at] = [null, null]);
const begin = (scene) => {
  [at, began] = [scene, performance.now()];
  return film[scene].answer;
};
const answer = (structuredContent) => ({ content: [], structuredContent });

async function news({ seen, item }) {
  const now = frame();
  if (now !== shown) [shown, event] = [now, event + 1];
  if (seen === event) return answer({ event });
  const number = event;
  const place = item && placed(item);
  const [main, detail] = await Promise.all([now.main && get(now.main), place && get(place)]);
  return answer({ event: number, main, desk: { ...now.desk, event: number }, ...(detail && { item, detail: detail.structuredContent.view }) });
}

const placed = (item) => (at === null ? null : film[at].places[`${frame().desk.revision} ${item}`]);
function called({ n, move, work }) {
  const calls = at === null ? [] : (film[at].calls[`${frame().desk.last_call} ${work}`] ?? []);
  const found = calls.findIndex(([number]) => number === n);
  return found < 0 ? null : calls[found + move]?.[1];
}

async function click(name, args) {
  if (name === "poll_desk") return news(args);
  if (name === "show_call") {
    const [run, call] = [film, called(args)]; // the list may grow meanwhile; the call stays the same
    return current(() => (film === run ? call : null));
  }
  if (name === "show_panel") return current(() => placed(args.item));
  if (name === "open_incident" || name === "stop_run") return home(), answer({});
  if (name === "start_replay" && site.films[args.replay]) {
    renew = fresh(site.films[args.replay][0].frames.at(-1).desk.incident_id); // not the id of the run, which is another one
    [film, pace] = [renew(site.films[args.replay]), args.fast ? site.fast : 1];
    film.forEach((s) => s.frames.forEach((f) => f.main && get(f.main).catch(() => {}))); // so that no picture comes late
    return begin(0);
  }
  if (at !== null && film[at].on === key(name, args)) return film[at].answer; // a double click
  const next = film?.findIndex((s) => s.after === at && s.on === key(name, args)) ?? -1;
  if (next < 0) throw new Error(site.refused);
  return begin(next);
}

await open(site.home, async (path, body) => {
  if (path === "/ui/tool") return click(body.name, body.arguments);
  if (path === "/ui/message") throw new Error(site.refused);
  return {};
}, site.links);
