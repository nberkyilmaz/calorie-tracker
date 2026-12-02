// The dashboard: one fetch of /api/overview, drawn with plain SVG.
// Every label that comes from the log goes in with textContent, never innerHTML.
"use strict";

const NS = "http://www.w3.org/2000/svg";
const KEY = "calorie-tracker-token";
const $ = (id) => document.getElementById(id);
let data = null;

// --- token -------------------------------------------------------------------

function readToken() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const fromHash = hash.get("token");
  if (fromHash) {
    try { localStorage.setItem(KEY, fromHash); } catch (e) { /* private mode: use it for this visit */ }
    history.replaceState(null, "", location.pathname + location.search);
    return fromHash;
  }
  try { return localStorage.getItem(KEY); } catch (e) { return null; }
}

let token = readToken();

function showLogin(message) {
  $("dashboard").hidden = true;
  $("tabs").hidden = true;
  $("login").hidden = false;
  $("login-error").textContent = message || "";
}

$("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  // The whole dashboard link works too: a home screen app can start without the browser's storage.
  const typed = $("token").value.trim();
  const link = typed.match(/(?:[#&?]token=|\/mcp\/)([\w-]+)/);
  token = link ? link[1] : typed;
  try { localStorage.setItem(KEY, token); } catch (e) { /* keep it in memory */ }
  load();
});

$("forget").addEventListener("click", () => {
  try { localStorage.removeItem(KEY); } catch (e) { /* nothing stored */ }
  token = null;
  showLogin("Forgotten on this device.");
});

$("refresh").addEventListener("click", () => refresh());

// A home screen app stays open for days, so it has to notice two things by itself when it comes
// back to the front: food logged by voice since, and a newer version of this page.
async function pageVersion() {
  const tags = await Promise.all(["/app.js", "/style.css"].map(async (path) => {
    const response = await fetch(path, { method: "HEAD", cache: "no-store" });
    return response.ok ? response.headers.get("etag") : null;
  }));
  return tags.every(Boolean) ? tags.join() : null;
}

const loadedVersion = pageVersion().catch(() => null);

async function refresh() {
  const typing = $("log-input").value.trim() || $("token").value.trim();
  if (!typing) {
    const [before, now] = await Promise.all([loadedVersion, pageVersion().catch(() => null)]);
    if (before && now && before !== now) {
      location.reload();
      return;
    }
  }
  if (token) await load();
}

// Pull down at the top to refresh. iOS gives home screen apps no such gesture of their own
// (navigator.standalone exists only there).
if (navigator.standalone) {
  const root = document.documentElement;
  const main = $("app");
  const note = $("pull");
  const READY = 48; // how far the page has moved, in px
  let startY = null;
  let moved = 0;
  let busy = false;
  root.classList.add("home-screen");
  const shift = (px) => {
    moved = px;
    main.style.transform = px ? `translateY(${px}px)` : "";
    note.style.opacity = px ? Math.min(1, px / READY) : 0;
  };
  const inScrolledList = (node) => {
    for (let n = node; n && n !== main; n = n.parentElement) if (n.scrollTop > 0) return true;
    return false;
  };
  document.addEventListener("touchstart", (e) => {
    startY = !busy && e.touches.length === 1 && window.scrollY <= 0 && !inScrolledList(e.target) ? e.touches[0].clientY : null;
  }, { passive: true });
  document.addEventListener("touchmove", (e) => {
    if (startY == null) return;
    const pulled = e.touches[0].clientY - startY;
    if (window.scrollY > 0 || pulled < 0) {
      startY = null;
      root.classList.remove("pulling");
      shift(0);
      return;
    }
    if (pulled < 10) return; // a tap, not a pull
    root.classList.add("pulling");
    shift(Math.min(80, (pulled - 10) * 0.5));
    note.textContent = moved >= READY ? "Let go to refresh" : "Pull to refresh";
  }, { passive: true });
  const end = async (go) => {
    if (startY == null) return;
    startY = null;
    root.classList.remove("pulling");
    if (!go || moved < READY) return shift(0);
    busy = true;
    note.textContent = "Refreshing...";
    shift(READY);
    try { await refresh(); } finally {
      busy = false;
      shift(0);
    }
  };
  document.addEventListener("touchend", () => end(true));
  document.addEventListener("touchcancel", () => end(false));
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
});

// On iOS the home screen app doesn't share the browser's storage, so it asks for the token once.
$("copy-link").addEventListener("click", async () => {
  const button = $("copy-link");
  const label = button.textContent;
  try {
    await navigator.clipboard.writeText(`${location.origin}/#token=${token}`);
    button.textContent = "Copied. It opens your log, so keep it private.";
  } catch (e) {
    button.textContent = "Couldn't copy it here.";
  }
  setTimeout(() => { button.textContent = label; }, 4000);
});

$("download").addEventListener("click", async () => {
  const response = await fetch("/api/export", { headers: { authorization: `Bearer ${token}` } });
  if (!response.ok) return;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = `calorie-log-${data ? data.today : "export"}.md`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json", ...(options.headers || {}) },
  });
  if (response.status === 401) throw new Error("token");
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function load() {
  if (!token) return showLogin();
  document.body.classList.add("loading");
  try {
    data = await api("/api/overview");
    $("login").hidden = true;
    $("dashboard").hidden = false;
    $("tabs").hidden = false;
    render();
  } catch (error) {
    if (error.message === "token") showLogin("That token didn't work.");
    else $("updated").textContent = `Couldn't refresh (${error.message}).`;
  } finally {
    document.body.classList.remove("loading");
  }
}

// --- tabs ----------------------------------------------------------------------

const TABS = ["today", "gym", "weight", "food"];
const scrolled = {}; // each tab keeps its place
let tab = null;

function drawCharts() {
  // A chart is as wide as its card, so it is drawn when its tab is showing.
  if (tab === "weight") drawWeight();
  if (tab === "food") drawCalories();
}

function showTab(name) {
  if (name === tab) {
    window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    return;
  }
  if (tab) scrolled[tab] = window.scrollY;
  tab = name;
  for (const panel of document.querySelectorAll(".tab")) panel.hidden = panel.dataset.tab !== name;
  for (const button of document.querySelectorAll("#tabs button")) {
    if (button.dataset.go === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  // In the address, so that a reload (a new version of the page) comes back to the same tab.
  history.replaceState(null, "", name === "today" ? location.pathname : `#${name}`);
  if (data) drawCharts();
  window.scrollTo(0, scrolled[name] || 0);
}

for (const button of document.querySelectorAll("#tabs button")) button.addEventListener("click", () => showTab(button.dataset.go));
showTab(TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "today");

// --- helpers -----------------------------------------------------------------

const fmt = (n) => (n == null ? "–" : Math.round(n).toLocaleString("en-CA"));
const fmt1 = (n) => (n == null ? "–" : n.toFixed(1));
const parseDay = (s) => new Date(`${s}T12:00:00`);
const dayLabel = (s, opts = { weekday: "short", month: "short", day: "numeric" }) =>
  parseDay(s).toLocaleDateString("en-CA", opts);
const addDays = (s, n) => {
  const d = parseDay(s);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
};

function svg(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (parent) parent.appendChild(node);
  return node;
}

function text(parent, x, y, value, cls, anchor = "start") {
  const node = svg("text", { x, y, class: cls, "text-anchor": anchor }, parent);
  node.textContent = value;
  return node;
}

function niceTicks(min, max, count = 4) {
  const span = max - min || 1;
  const raw = span / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) || raw;
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(+v.toFixed(6));
  return ticks;
}

// A bar with a 4px rounded top and a square foot on the baseline.
function columnPath(x, y, w, h) {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

function tooltip(container) {
  let tip = container.querySelector(".tooltip");
  if (!tip) {
    tip = document.createElement("div");
    tip.className = "tooltip";
    tip.hidden = true;
    container.appendChild(tip);
  }
  return {
    show(x, y, build) {
      tip.replaceChildren();
      build(tip);
      tip.hidden = false;
      const width = container.clientWidth;
      const left = Math.min(Math.max(0, x + 12), width - tip.offsetWidth);
      tip.style.left = `${left}px`;
      tip.style.top = `${Math.max(0, y - tip.offsetHeight - 8)}px`;
    },
    hide() { tip.hidden = true; },
  };
}

function tipRow(tip, color, value, label) {
  const row = document.createElement("div");
  row.className = "t-row";
  if (color) {
    const key = document.createElement("span");
    key.className = "t-key";
    key.style.background = color;
    row.appendChild(key);
  }
  const strong = document.createElement("strong");
  strong.textContent = value;
  row.appendChild(strong);
  const span = document.createElement("span");
  span.textContent = label;
  row.appendChild(span);
  tip.appendChild(row);
}

function tipLine(tip, cls, value) {
  const div = document.createElement("div");
  div.className = cls;
  div.textContent = value;
  tip.appendChild(div);
}

function legend(container, keys) {
  container.replaceChildren();
  for (const [kind, color, label] of keys) {
    const key = document.createElement("span");
    key.className = "key";
    const mark = document.createElement("span");
    mark.className = kind;
    if (color) mark.style.background = color;
    key.append(mark, document.createTextNode(label));
    container.appendChild(key);
  }
}

function table(node, head, rows) {
  node.replaceChildren();
  const tr = node.insertRow();
  head.forEach(([label, numeric]) => {
    const th = document.createElement("th");
    th.textContent = label;
    if (numeric) th.className = "num";
    tr.appendChild(th);
  });
  rows.forEach((row) => {
    const r = node.insertRow();
    row.forEach((value, i) => {
      const td = r.insertCell();
      td.textContent = value;
      if (head[i][1]) td.className = "num";
    });
  });
}

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// --- sections ----------------------------------------------------------------

function render() {
  const today = data.days.find((d) => d.date === data.today) || { kcal: 0, entries: 0 };
  const target = data.targets.kcal;
  $("when").textContent = dayLabel(data.today, { weekday: "long", month: "long", day: "numeric" });
  $("updated").textContent = `Updated ${new Date().toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit" })}`;

  $("today-kcal").textContent = fmt(today.kcal);
  const left = target - today.kcal;
  $("today-of").textContent = `of ${fmt(target)} kcal · ${left >= 0 ? `${fmt(left)} left` : `${fmt(-left)} over`}`;
  const meter = $("today-meter");
  meter.classList.toggle("over", left < 0);
  meter.firstElementChild.style.width = `${Math.min(100, (today.kcal / target) * 100)}%`;
  meter.setAttribute("aria-valuenow", today.kcal);
  meter.setAttribute("aria-valuemax", target);
  $("today-note").textContent =
    today.likely_low != null && (today.likely_low !== today.kcal || today.likely_high !== today.kcal)
      ? `Likely ${fmt(today.likely_low) === fmt(today.likely_high) ? `about ${fmt(today.likely_low)}` : `${fmt(today.likely_low)} to ${fmt(today.likely_high)}`}; the total uses the rounded-up numbers.`
      : "Estimates are rounded up; exercise is not eaten back.";

  const t = data.targets;
  const tiles = [
    ["Protein", today.protein_g != null ? `${fmt(today.protein_g)} g` : "–", t.protein_low ? `target ${fmt(t.protein_low)} to ${fmt(t.protein_high)} g` : ""],
    ["Fat", today.fat_g != null ? `${fmt(today.fat_g)} g` : "–", ""],
    ["Carbs", today.carbs_g != null ? `${fmt(today.carbs_g)} g` : "–", ""],
    ["Fibre", today.fibre_g != null ? `${fmt(today.fibre_g)} g` : "–", "aim for 30 g"],
  ];
  $("today-tiles").replaceChildren(
    ...tiles.map(([label, value, note]) => {
      const tile = document.createElement("div");
      tile.className = "tile";
      for (const [cls, content] of [["label", label], ["value", value], ["note", note]]) {
        const div = document.createElement("div");
        div.className = cls;
        div.textContent = content;
        tile.appendChild(div);
      }
      return tile;
    }),
  );

  drawFacts();
  const list = $("today-items");
  list.replaceChildren();
  if (!data.today_items.length) {
    const li = document.createElement("li");
    li.textContent = "No food logged yet today.";
    li.style.gridTemplateColumns = "1fr";
    list.appendChild(li);
  }
  for (const item of data.today_items) {
    const li = document.createElement("li");
    const time = document.createElement("span");
    time.className = "time";
    time.textContent = item.time || "";
    const name = document.createElement("span");
    name.textContent = item.text;
    const kcal = document.createElement("span");
    kcal.className = "kcal";
    kcal.textContent = fmt(item.kcal);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${item.text}`);
    remove.addEventListener("click", () => runTool("remove_entry", { entry_id: String(item.id) }));
    li.append(time, name, kcal, remove);
    list.appendChild(li);
  }

  drawCharts();
  drawWeek();
  drawTraining();
  drawBackup();
  drawSources();
  drawLifts();
  drawFoods();
  drawChecks();
}

// This morning's weight and today's workouts: logged too, even before any food is.
function drawFacts() {
  const facts = [];
  const points = data.weights.points;
  const index = points.findIndex(([d]) => d === data.today);
  if (index >= 0) {
    const [, lb] = points[index];
    const before = points[index - 1];
    const change = before ? Math.round((lb - before[1]) * 10) / 10 : null;
    const since = before && (before[0] === addDays(data.today, -1) ? "yesterday" : dayLabel(before[0], { month: "short", day: "numeric" }));
    const note = change == null ? "" : change === 0 ? `, same as ${since}` : `, ${change < 0 ? "down" : "up"} ${fmt1(Math.abs(change))} from ${since}`;
    facts.push(["Weight", `${fmt1(lb)} lb${note}`]);
  } else {
    facts.push(["Weight", "Not weighed in yet"]);
  }
  for (const w of data.workouts.filter((item) => item.date === data.today)) {
    const known = w.kcal_estimate && !/\(about/.test(w.summary);
    facts.push(["Workout", known ? `${w.summary} (about ${fmt(w.kcal_estimate)} kcal)` : w.summary]);
  }
  $("today-facts").replaceChildren(...facts.map(([label, value]) => {
    const row = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    row.append(dt, dd);
    return row;
  }));
}

function drawWeek() {
  const now = data.week;
  const before = data.last_week;
  const t = data.targets;
  const grams = (n) => (n == null ? "–" : `${fmt(n)} g`);
  const change = (n) => (n == null ? "–" : `${n < 0 ? "−" : "+"}${fmt1(Math.abs(n))} lb`);
  $("week-sub").textContent = `Daily averages. Target ${fmt(t.kcal)} kcal` +
    (t.protein_low ? ` and ${fmt(t.protein_low)} to ${fmt(t.protein_high)} g of protein.` : ".");
  const rows = [
    ["Calories", fmt, "avg_kcal"],
    ["Protein", grams, "avg_protein"],
    ["Fibre", grams, "avg_fibre"],
    ["Weight change", change, "change"],
    ["Workouts", (list) => String(list.length), "workouts"],
    ["Days of food logged", String, "logged_days"],
  ];
  const node = $("weeks");
  node.replaceChildren();
  const head = node.insertRow();
  for (const label of ["", "This week", "Last week"]) {
    const th = document.createElement(label ? "th" : "td");
    if (label) th.scope = "col";
    th.textContent = label;
    head.appendChild(th);
  }
  for (const [label, show, key] of rows) {
    const row = node.insertRow();
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = label;
    row.appendChild(th);
    for (const week of [now, before]) row.insertCell().textContent = show(week[key]);
  }

  $("week-notice").replaceChildren();
  if (now.stalled === true) {
    const notice = document.createElement("p");
    notice.className = "notice";
    notice.textContent = "No drop in the weekly average for two weeks: by your rule, trim 100 to 200 kcal.";
    $("week-notice").appendChild(notice);
  }
  $("week-words").replaceChildren(...[now, before].map((week) => {
    const p = document.createElement("p");
    p.textContent = week.text;
    return p;
  }));
}

const daysAgo = (d) => {
  const ago = Math.round((parseDay(data.today) - parseDay(d)) / 864e5);
  return ago === 0 ? "today" : ago === 1 ? "yesterday" : `${ago} days ago`;
};

// Which day comes next, how many this week, and what each day of the last two weeks was.
function drawTraining() {
  const { next, weeks, goal } = data.training;
  const make = (tag, cls, content) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (content != null) node.textContent = content;
    return node;
  };
  const button = $("next-day");
  button.textContent = next ? next.day[0].toUpperCase() + next.day.slice(1) : "Any day";
  button.disabled = !next;
  button.onclick = () => next && $(`gym-${next.day}`)?.scrollIntoView({ behavior: "smooth" });
  $("next-note").textContent = !next ? "Nothing logged yet" : next.last ? `Last done ${daysAgo(next.last)}` : "Not done yet";
  const done = weeks[0].gym_days;
  $("gym-days").replaceChildren(document.createTextNode(String(done)), make("span", "", ` of ${goal}`));
  $("gym-pips").replaceChildren(...Array.from({ length: Math.max(goal, done) }, (_, i) => make("span", i < done ? "done" : "")));

  $("training-weeks").replaceChildren(...weeks.map((week, index) => {
    const box = make("div", "train-week");
    const heading = make("h3", "", index === 0 ? "This week" : "Last week");
    heading.appendChild(make("span", "", `${week.gym_days} gym day${week.gym_days === 1 ? "" : "s"}`));
    const list = make("ul", "train-days");
    list.append(...week.days.map((day) => {
      const item = make("li", day.date === data.today ? "today" : day.date > data.today ? "ahead" : "");
      const all = [...day.gym, ...day.cardio];
      item.setAttribute("aria-label", `${dayLabel(day.date)}: ${all.join(", ") || (day.date > data.today ? "not yet" : "rest")}`);
      item.append(
        make("div", "dow", dayLabel(day.date, { weekday: "short" }).replace(".", "")),
        make("div", "dom", String(parseDay(day.date).getDate())),
        ...day.gym.map((name) => make("span", "act gym", name)),
        ...day.cardio.map((name) => make("span", "act", name)),
      );
      return item;
    }));
    box.append(heading, list);
    return box;
  }));
  legend($("training-legend"), [["box gym", null, "Gym"], ["box", null, "Other activity"]]);
}

function drawBackup() {
  const last = data.last_backup;
  const old = !last || (parseDay(data.today) - parseDay(last)) / 864e5 > 14;
  $("backed-up").textContent = last ? `Backed up to your computer ${daysAgo(last)}${old ? ". Turn the computer on to make a new one" : ""}` : "No backup on your computer yet";
  $("backed-up").classList.toggle("warn", old);
}

// Push, pull and legs, in the order the server gives: the biggest compound lift first.
function drawLifts() {
  const shortDay = (d) => dayLabel(d, { month: "short", day: "numeric" });
  const el = (tag, cls, content) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (content != null) node.textContent = content;
    return node;
  };
  $("gym-notes").replaceChildren(...data.gym.notes.map((note) => {
    const box = el("div", "gym-note");
    box.append(el("div", "day", `Your note, ${shortDay(note.date)}`), el("p", "", note.text));
    return box;
  }));

  const drawLift = (lift) => {
    const box = el("div", "lift");
    const name = el("div", "name");
    name.appendChild(el("span", "", lift.name));
    if (lift.status === "planned") name.appendChild(el("span", "tag", "Planned"));
    else if (lift.estimated_max != null) name.appendChild(el("span", "", `${fmt(lift.estimated_max)} lb`));
    box.appendChild(name);
    if (lift.goal) {
      const meter = el("div", "meter");
      const fill = el("span");
      fill.style.width = `${Math.min(100, ((lift.estimated_max || 0) / lift.goal) * 100)}%`;
      meter.appendChild(fill);
      box.appendChild(meter);
    }
    const parts = {
      logged: () => [`Best set ${lift.best_text.replace(" x ", " × ")} on ${shortDay(lift.best_date)}`],
      goal: () => ["No sets logged yet"],
      planned: () => ["From your note, no sets logged yet"],
      "in words": () => [`Done on ${shortDay(lift.last_date)}, not saved as sets yet`],
    }[lift.status]();
    if (lift.goal) {
      const gap = lift.goal - (lift.estimated_max || 0);
      parts.push(lift.estimated_max == null ? `goal ${fmt(lift.goal)} lb` : gap > 0 ? `${fmt(gap)} lb to your ${fmt(lift.goal)} goal` : `your ${fmt(lift.goal)} goal is reached`);
    }
    box.appendChild(el("div", "detail", parts.join(" · ")));
    return box;
  };

  const following = data.training.next && data.training.next.day;
  const groups = [["push", "Push"], ["pull", "Pull"], ["legs", "Legs"], ["other", "Other"]]
    .map(([day, title]) => [day, title, data.lifts.filter((lift) => lift.day === day)])
    .filter(([, , lifts]) => lifts.length);
  $("lifts").replaceChildren(...groups.map(([day, title, lifts]) => {
    const group = el("div", "gym-day");
    group.id = `gym-${day}`;
    const heading = el("h3");
    const label = el("div", "", title);
    if (day === following) label.appendChild(el("span", "tag", "Next up"));
    heading.appendChild(label);
    const last = data.gym.last[day];
    if (last) heading.appendChild(el("span", "", `Last on ${shortDay(last)}, ${daysAgo(last)}`));
    group.append(heading, ...lifts.map(drawLift));
    return group;
  }));
  if (!groups.length) $("lifts").textContent = "No sets yet. Say: \"Bench, three sets of eight at 135.\"";
}

function drawSources() {
  const node = $("sources");
  node.replaceChildren();
  const top = data.sources.slice(0, 8);
  const max = Math.max(1, ...top.map((s) => s.kcal));
  // The share is of everything logged in the same 60 days, not only of the foods listed.
  const total = data.days.reduce((sum, d) => sum + d.kcal, 0) || 1;
  for (const source of top) {
    const row = document.createElement("div");
    row.className = "source";
    const name = document.createElement("div");
    name.className = "name";
    const a = document.createElement("span");
    a.textContent = source.name;
    const b = document.createElement("span");
    b.textContent = `${fmt(source.kcal)} kcal · ${Math.round((source.kcal / total) * 100)}% · ${source.days} day${source.days === 1 ? "" : "s"}`;
    name.append(a, b);
    const track = document.createElement("div");
    track.className = "bar-track";
    const bar = document.createElement("div");
    bar.className = "bar-fill";
    bar.style.width = `${(source.kcal / max) * 100}%`;
    track.appendChild(bar);
    row.append(name, track);
    node.appendChild(row);
  }
  if (!top.length) node.textContent = "Nothing logged yet.";
}

function drawFoods() {
  const filter = $("food-filter");
  const paint = () => {
    const wanted = filter.value.trim().toLowerCase();
    const node = $("foods");
    node.replaceChildren();
    for (const food of data.foods.filter((f) => !wanted || f.name.toLowerCase().includes(wanted))) {
      const li = document.createElement("li");
      li.textContent = food.text;
      node.appendChild(li);
    }
  };
  filter.oninput = paint;
  paint();
  const meals = $("meals");
  meals.replaceChildren();
  for (const meal of data.meals || []) {
    const li = document.createElement("li");
    const name = document.createElement("strong");
    name.textContent = meal.name;
    li.append(name, document.createTextNode(`: ${meal.items.map((i) => i.food).join("; ")}`));
    meals.appendChild(li);
  }
  if (!(data.meals || []).length) meals.textContent = "None yet.";
}

function drawChecks() {
  const node = $("checks");
  node.replaceChildren();
  const seen = new Set();
  for (const check of data.checks) {
    const key = `${check.check_name}|${check.message}`;
    if (!seen.has(key)) {
      seen.add(key);
      const li = document.createElement("li");
      const level = document.createElement("span");
      level.className = `level ${check.level}`;
      level.textContent = check.level;
      li.append(level, document.createTextNode(check.message));
      node.appendChild(li);
    }
    if (check.item) {
      const li = document.createElement("li");
      li.style.paddingLeft = "36px";
      li.style.color = "var(--ink-2)";
      li.textContent = check.item;
      node.appendChild(li);
    }
  }
  $("checks-box").hidden = !data.checks.length;
  $("checks-box").open = data.checks.some((check) => check.level === "error");
}

// --- weight chart ----------------------------------------------------------------

function weightSummary(goalLb) {
  const { slope_lb_week: slope, goal_date: goal, maintenance } = data.weights;
  const parts = [];
  if (slope == null) parts.push("Too few weigh-ins yet for a weekly rate.");
  else if (Math.abs(slope) < 0.05) parts.push("Your weight is holding steady.");
  else parts.push(`You're ${slope < 0 ? "losing" : "gaining"} ${fmt1(Math.abs(slope))} lb a week.`);
  if (goal && goalLb) {
    const when = { month: "long", day: "numeric", ...(goal.slice(0, 4) === data.today.slice(0, 4) ? {} : { year: "numeric" }) };
    parts.push(`At this rate you reach ${fmt(goalLb)} lb around ${dayLabel(goal, when)}.`);
  }
  if (maintenance.ready) parts.push(`You burn about ${fmt(Math.round(maintenance.likely / 10) * 10)} kcal a day.`);
  else parts.push(`Not enough yet to work out what you burn a day: ${maintenance.reason}.`);
  return parts.join(" ");
}

function drawWeight() {
  const container = $("weight-chart");
  container.replaceChildren();
  const w = data.weights;
  const points = w.points.map(([d, lb]) => ({ d, lb }));
  const rolling = new Map(w.rolling.map(([d, lb]) => [d, lb]));
  const goalLb = data.targets.goal_kg ? data.targets.goal_kg * 2.20462 : null;
  const last = points[points.length - 1];
  $("weight-sub").textContent = last
    ? `Morning weigh-ins. 7-day average ${fmt1(rolling.get(last.d))} lb` +
      (goalLb ? `; goal ${fmt(goalLb)} lb, ${fmt1(rolling.get(last.d) - goalLb)} to go.` : ".")
    : "No morning weigh-ins yet.";
  $("weight-progress").textContent = last ? weightSummary(goalLb) : "";
  $("weight-notes").replaceChildren();
  legend($("weight-legend"), [["dot", css("--series-1"), "Morning weigh-in"], ["line", css("--series-2"), "7-day average"], ["dot", css("--muted"), "Note, listed below"]]);
  table($("weight-table"), [["Date", false], ["Weigh-in (lb)", true], ["7-day average", true]],
    points.map((p) => [dayLabel(p.d), fmt1(p.lb), fmt1(rolling.get(p.d))]));
  if (!points.length) return;

  const width = Math.max(280, container.clientWidth);
  const height = 220;
  const m = { left: 40, right: 44, top: 22, bottom: 24 };
  const first = points[0].d;
  const end = data.today > last.d ? data.today : last.d;
  const days = Math.max(6, (parseDay(end) - parseDay(first)) / 864e5);
  const lbs = points.map((p) => p.lb);
  const lo = Math.floor(Math.min(...lbs) - 0.5);
  const hi = Math.ceil(Math.max(...lbs) + 0.5);
  const x = (d) => m.left + ((parseDay(d) - parseDay(first)) / 864e5 / days) * (width - m.left - m.right);
  const y = (lb) => m.top + (1 - (lb - lo) / (hi - lo)) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Morning weight and its 7-day average" }, container);

  for (const tick of niceTicks(lo, hi, 4)) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: "grid-line" }, root);
    text(root, m.left - 6, y(tick) + 4, String(tick), "axis-label", "end");
  }
  const stepX = Math.max(1, Math.ceil(days / 4));
  for (let i = 0; i <= days; i += stepX) {
    const d = addDays(first, i);
    text(root, x(d), height - 6, dayLabel(d, { month: "short", day: "numeric" }), "axis-label", "middle");
  }

  const avg = points.filter((p) => rolling.has(p.d)).map((p) => [x(p.d), y(rolling.get(p.d))]);
  if (avg.length > 1) {
    svg("polyline", { points: avg.map((p) => p.join(",")).join(" "), fill: "none", stroke: css("--series-2"), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, root);
  }
  for (const p of points) {
    svg("circle", { cx: x(p.d), cy: y(p.lb), r: 4.5, fill: css("--series-1"), stroke: css("--surface"), "stroke-width": 2 }, root);
  }
  const lastAvg = rolling.get(last.d);
  if (lastAvg != null) text(root, x(last.d) + 8, y(lastAvg) + 4, fmt1(lastAvg), "label");

  // Notes along the top: things that move the scale.
  const notes = [...data.events.map((e) => ({ d: e.date, text: e.short })), ...data.salty_days.map((s) => ({ d: s.date, text: `Salty: ${s.foods.join(", ")}` }))]
    .filter((n) => n.d >= first && n.d <= end);
  const byDay = new Map();
  for (const n of notes) byDay.set(n.d, [...(byDay.get(n.d) || []), n.text]);
  for (const [d] of byDay) svg("circle", { cx: x(d), cy: 8, r: 4, class: "event" }, root);
  // The same notes in words, newest first: a dot alone doesn't say what happened.
  $("weight-notes").replaceChildren(...[...byDay].sort(([a], [b]) => b.localeCompare(a)).slice(0, 6).map(([d, lines]) => {
    const li = document.createElement("li");
    const day = document.createElement("span");
    day.className = "day";
    day.textContent = dayLabel(d, { month: "short", day: "numeric" });
    const what = document.createElement("span");
    what.textContent = lines.join("; ");
    li.append(day, what);
    return li;
  }));

  const cross = svg("line", { y1: m.top - 8, y2: height - m.bottom, class: "crosshair", visibility: "hidden" }, root);
  const tip = tooltip(container);
  const hit = svg("rect", { x: m.left, y: 0, width: width - m.left - m.right, height, class: "hit", tabindex: 0 }, root);
  const dates = [...new Set([...points.map((p) => p.d), ...byDay.keys()])].sort();
  const show = (d) => {
    const px = x(d);
    cross.setAttribute("x1", px);
    cross.setAttribute("x2", px);
    cross.setAttribute("visibility", "visible");
    const scale = container.clientWidth / width;
    tip.show(px * scale, m.top * scale + 20, (t) => {
      tipLine(t, "t-date", dayLabel(d));
      const point = points.find((p) => p.d === d);
      if (point) tipRow(t, css("--series-1"), `${fmt1(point.lb)} lb`, "weigh-in");
      if (rolling.has(d)) tipRow(t, css("--series-2"), `${fmt1(rolling.get(d))} lb`, "7-day average");
      for (const note of byDay.get(d) || []) tipLine(t, "t-note", note.length > 120 ? `${note.slice(0, 117)}...` : note);
    });
  };
  const nearest = (clientX) => {
    const box = root.getBoundingClientRect();
    const px = ((clientX - box.left) / box.width) * width;
    return dates.reduce((best, d) => (Math.abs(x(d) - px) < Math.abs(x(best) - px) ? d : best), dates[0]);
  };
  hit.addEventListener("pointermove", (e) => show(nearest(e.clientX)));
  hit.addEventListener("pointerleave", () => { tip.hide(); cross.setAttribute("visibility", "hidden"); });
  let focusIndex = dates.length - 1;
  hit.addEventListener("focus", () => show(dates[focusIndex]));
  hit.addEventListener("blur", () => { tip.hide(); cross.setAttribute("visibility", "hidden"); });
  hit.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") focusIndex = Math.max(0, focusIndex - 1);
    else if (e.key === "ArrowRight") focusIndex = Math.min(dates.length - 1, focusIndex + 1);
    else return;
    e.preventDefault();
    show(dates[focusIndex]);
  });
}

// --- calories chart ----------------------------------------------------------------

function drawCalories() {
  const container = $("kcal-chart");
  container.replaceChildren();
  const target = data.targets.kcal;
  const byDay = new Map(data.days.map((d) => [d.date, d]));
  const firstLogged = data.days.find((d) => d.entries)?.date || data.today;
  const monthAgo = addDays(data.today, -27);
  const weekAgo = addDays(data.today, -6);
  const from = firstLogged < monthAgo ? monthAgo : firstLogged > weekAgo ? weekAgo : firstLogged;
  const days = [];
  for (let d = from; d <= data.today; d = addDays(d, 1)) days.push(d);
  $("kcal-title").textContent = from === monthAgo ? "Calories, last four weeks" : `Calories since ${dayLabel(from, { month: "long", day: "numeric" })}`;
  const logged = days.filter((d) => byDay.get(d)?.entries);
  const avg = logged.length ? logged.reduce((s, d) => s + byDay.get(d).kcal, 0) / logged.length : null;
  $("kcal-sub").textContent = logged.length
    ? `${logged.length} day${logged.length === 1 ? "" : "s"} logged, averaging ${fmt(avg)} against ${fmt(target)}.`
    : "Nothing logged in the last four weeks.";
  legend($("kcal-legend"), [["swatch", css("--series-1"), "Logged (estimates rounded up)"], ["tick", null, "Likely range"], ["line", css("--ink-2"), `Target ${fmt(target)}`]]);
  table($("kcal-table"), [["Date", false], ["Logged", true], ["Likely", true], ["Protein (g)", true]],
    logged.map((d) => {
      const r = byDay.get(d);
      return [dayLabel(d), fmt(r.kcal), r.likely_low === r.likely_high ? fmt(r.likely_low) : `${fmt(r.likely_low)}–${fmt(r.likely_high)}`, fmt(r.protein_g)];
    }));

  const width = Math.max(280, container.clientWidth);
  const height = 220;
  const m = { left: 40, right: 12, top: 16, bottom: 24 };
  const max = Math.max(target * 1.2, ...logged.map((d) => byDay.get(d).kcal));
  const ticks = niceTicks(0, max, 4);
  const top = ticks[ticks.length - 1];
  const band = (width - m.left - m.right) / days.length;
  const barW = Math.min(24, Math.max(3, band - 2));
  const y = (v) => m.top + (1 - v / top) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Calories per day against the target" }, container);
  for (const tick of ticks) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: tick === 0 ? "base-line" : "grid-line" }, root);
    text(root, m.left - 6, y(tick) + 4, tick >= 1000 ? `${tick / 1000}K` : String(tick), "axis-label", "end");
  }
  days.forEach((d, i) => {
    // Weekly, plus today where it doesn't run into the last of those.
    const fromEnd = days.length - 1 - i;
    if (i % 7 === 0 ? fromEnd === 0 || fromEnd > 2 : fromEnd === 0) {
      text(root, m.left + band * i + band / 2, height - 6, dayLabel(d, { month: "short", day: "numeric" }), "axis-label", "middle");
    }
  });
  const tip = tooltip(container);
  days.forEach((d, i) => {
    const r = byDay.get(d);
    if (!r || !r.entries) return;
    const cx = m.left + band * i + band / 2;
    const h = y(0) - y(r.kcal);
    const bar = svg("path", { d: columnPath(cx - barW / 2, y(r.kcal), barW, h), fill: css("--series-1"), class: "bar" }, root);
    if (r.likely_low !== r.kcal || r.likely_high !== r.kcal) {
      svg("line", { x1: cx, x2: cx, y1: y(r.likely_high), y2: y(r.likely_low), stroke: css("--ink-2"), "stroke-width": 2, "stroke-linecap": "round" }, root);
    }
    const hit = svg("rect", { x: m.left + band * i, y: m.top, width: band, height: height - m.top - m.bottom, class: "hit", tabindex: 0, "aria-label": `${dayLabel(d)}: ${fmt(r.kcal)} kcal` }, root);
    const show = () => {
      bar.classList.add("active");
      const scale = container.clientWidth / width;
      tip.show(cx * scale, y(r.kcal) * scale, (t) => {
        tipLine(t, "t-date", dayLabel(d));
        tipRow(t, css("--series-1"), fmt(r.kcal), "logged");
        if (r.likely_low !== r.kcal || r.likely_high !== r.kcal) tipRow(t, css("--ink-2"), `${fmt(r.likely_low)}–${fmt(r.likely_high)}`, "likely");
        if (r.protein_g != null) tipRow(t, null, `${fmt(r.protein_g)} g`, "protein");
      });
    };
    const hide = () => { bar.classList.remove("active"); tip.hide(); };
    hit.addEventListener("pointerenter", show);
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("focus", show);
    hit.addEventListener("blur", hide);
  });
  // The target, drawn last so it reads over the bars. Its label is in the legend, clear of them.
  svg("line", { x1: m.left, x2: width - m.right, y1: y(target), y2: y(target), class: "ref-line" }, root);
}

// --- logging from the page --------------------------------------------------------

async function runTool(name, args) {
  const reply = $("log-reply");
  reply.classList.remove("error");
  reply.textContent = "…";
  try {
    const result = await api("/api/tool", { method: "POST", body: JSON.stringify({ name, arguments: args }) });
    reply.textContent = result.text;
    reply.classList.toggle("error", !!result.error);
    await load();
  } catch (error) {
    reply.textContent = error.message === "token" ? "The token stopped working." : `Couldn't reach the tracker (${error.message}).`;
    reply.classList.add("error");
  }
}

$("log-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("log-input");
  const raw = input.value.trim();
  if (!raw) return;
  // "Apple: 95" or "Apple 95 kcal" carries its own calories; "Sukkary dates, 3" is a count,
  // left to the label.
  const match = raw.match(/^(.*?):\s*(\d+(?:\.\d+)?)\s*(?:kcal|cal)?$/i) || raw.match(/^(.*?)\s+(\d+(?:\.\d+)?)\s*(?:kcal|cal)$/i);
  const item = match ? { food: match[1].trim(), kcal: Number(match[2]) } : { food: raw };
  input.value = "";
  runTool("log_food", { items: [item] });
});

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => data && drawCharts(), 150);
});

load();
