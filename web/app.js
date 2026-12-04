// The dashboard: one fetch of /api/overview, drawn with plain SVG.
// Every label that comes from the log goes in with textContent, never innerHTML.
"use strict";

const NS = "http://www.w3.org/2000/svg";
const KEY = "calorie-tracker-token";
const $ = (id) => document.getElementById(id);
let data = null;

// --- language and unit ---------------------------------------------------------
// Everyone's log says what they speak and whether they weigh themselves in lb or kg. The page is
// written in English; tr.js has each sentence in Turkish.

const TURKISH = window.TURKISH || {};
const turkish = () => data?.targets.language === "tr";
const locale = () => (turkish() ? "tr-TR" : "en-CA");
const keeps = (extra) => !data?.targets.extras || data.targets.extras.includes(extra);

// say("{n} days ago", { n: 3 })
function say(english, values = {}) {
  const sentence = (turkish() && TURKISH[english]) || english;
  return sentence.replace(/\{(\w+)\}/g, (whole, key) => (key in values ? values[key] : whole));
}

// The words that stand in index.html itself.
let translated = false;
function translatePage() {
  if (translated || !turkish()) return;
  translated = true;
  document.documentElement.lang = "tr";
  document.title = say(document.title);
  // What the home screen calls it when it is added from here.
  $("app-name").content = say($("app-name").content);
  $("manifest").href = "manifest-tr.webmanifest";
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const words = node.nodeValue.replace(/\s+/g, " ").trim();
    if (TURKISH[words]) node.nodeValue = node.nodeValue.replace(/\S[\s\S]*\S|\S/, () => TURKISH[words]);
  }
  for (const name of ["placeholder", "aria-label"]) {
    for (const node of document.querySelectorAll(`[${name}]`)) node.setAttribute(name, say(node.getAttribute(name)));
  }
}

// Weights come in lb, as they are stored.
const unit = () => (data?.targets.unit === "kg" ? "kg" : "lb");
const inUnit = (lb) => (unit() === "kg" ? lb / 2.20462 : lb);
const dailyTarget = () => (data.targets.chosen ? data.targets.kcal : null); // not everyone has one
const weightText = (lb, digits = 1) => `${digits ? fmt1(inUnit(lb)) : fmt(inUnit(lb))} ${unit()}`;
// On the bar: 62.5 kg, but 60 kg and not 60.0.
const loadText = (lb) => `${inUnit(lb).toLocaleString(locale(), { maximumFractionDigits: unit() === "kg" ? 2 : 1 })} ${unit()}`;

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
  showLogin(say("Forgotten on this device."));
});

$("refresh").addEventListener("click", () => refresh());

// A home screen app stays open for days, so it has to notice two things by itself when it comes
// back to the front: food logged by voice since, and a newer version of this page.
async function pageVersion() {
  const tags = await Promise.all(["/app.js", "/tr.js", "/style.css"].map(async (path) => {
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
    note.textContent = moved >= READY ? say("Let go to refresh") : say("Pull to refresh");
  }, { passive: true });
  const end = async (go) => {
    if (startY == null) return;
    startY = null;
    root.classList.remove("pulling");
    if (!go || moved < READY) return shift(0);
    busy = true;
    note.textContent = say("Refreshing...");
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
    button.textContent = say("Copied. It opens your log, so keep it private.");
  } catch (e) {
    button.textContent = say("Couldn't copy it here.");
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
    translatePage();
    showParts();
    render();
  } catch (error) {
    if (error.message === "token") showLogin(say("That token didn't work."));
    else $("updated").textContent = say("Couldn't refresh ({error}).", { error: error.message });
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

// Someone who only keeps food and weight gets no Gym tab.
function showParts() {
  document.querySelector("#tabs [data-go=gym]").hidden = !keeps("gym");
  $("week-more").hidden = turkish(); // the server writes that summary in English
  if (tab === "gym" && !keeps("gym")) showTab("today");
}

// --- helpers -----------------------------------------------------------------

const fmt = (n) => (n == null ? "–" : Math.round(n).toLocaleString(locale()));
const fmt1 = (n) => (n == null ? "–" : n.toLocaleString(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const parseDay = (s) => new Date(`${s}T12:00:00`);
const dayLabel = (s, opts = { weekday: "short", month: "short", day: "numeric" }) =>
  parseDay(s).toLocaleDateString(locale(), opts);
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
  const target = dailyTarget();
  $("when").textContent = dayLabel(data.today, { weekday: "long", month: "long", day: "numeric" });
  $("updated").textContent = say("Updated {time}", { time: new Date().toLocaleTimeString(locale(), { hour: "numeric", minute: "2-digit" }) });

  $("today-kcal").textContent = fmt(today.kcal);
  const left = target - today.kcal;
  if (!target) $("today-of").textContent = say("kcal · no target yet");
  else $("today-of").textContent = left >= 0
    ? say("of {target} kcal · {left} left", { target: fmt(target), left: fmt(left) })
    : say("of {target} kcal · {over} over", { target: fmt(target), over: fmt(-left) });
  const meter = $("today-meter");
  meter.hidden = !target;
  if (target) {
    meter.classList.toggle("over", left < 0);
    meter.firstElementChild.style.width = `${Math.min(100, (today.kcal / target) * 100)}%`;
    meter.setAttribute("aria-valuenow", today.kcal);
    meter.setAttribute("aria-valuemax", target);
  }
  const likely = { low: fmt(today.likely_low), high: fmt(today.likely_high) };
  if (today.likely_low != null && (today.likely_low !== today.kcal || today.likely_high !== today.kcal)) {
    $("today-note").textContent = likely.low === likely.high
      ? say("Likely about {low}; the total uses the rounded-up numbers.", likely)
      : say("Likely {low} to {high}; the total uses the rounded-up numbers.", likely);
  } else {
    $("today-note").textContent = keeps("gym") ? say("Estimates are rounded up; exercise is not eaten back.") : say("Estimates are rounded up.");
  }

  const t = data.targets;
  const tiles = [
    [say("Protein"), today.protein_g != null ? `${fmt(today.protein_g)} g` : "–",
      t.protein_low ? say("target {low} to {high} g", { low: fmt(t.protein_low), high: fmt(t.protein_high) }) : ""],
    [say("Fat"), today.fat_g != null ? `${fmt(today.fat_g)} g` : "–", ""],
    [say("Carbs"), today.carbs_g != null ? `${fmt(today.carbs_g)} g` : "–", ""],
    [say("Fibre"), today.fibre_g != null ? `${fmt(today.fibre_g)} g` : "–", say("aim for 30 g")],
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
    li.textContent = say("No food logged yet today.");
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
    remove.textContent = say("Remove");
    remove.setAttribute("aria-label", say("Remove {item}", { item: item.text }));
    remove.addEventListener("click", () => runTool("remove_entry", { entry_id: String(item.id) }));
    li.append(time, name, kcal, remove);
    list.appendChild(li);
  }

  drawCharts();
  drawWeek();
  drawTraining();
  drawSessions();
  drawMove();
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
    const values = { weight: weightText(lb) };
    let sentence = "{weight}";
    if (before) {
      // Between the two numbers as they are shown, so that the difference adds up.
      const change = Math.round(inUnit(lb) * 10 - Math.round(inUnit(before[1]) * 10)) / 10;
      values.change = fmt1(Math.abs(change));
      values.since = dayLabel(before[0], { month: "short", day: "numeric" });
      const moved = change === 0 ? "same as" : change < 0 ? "down {change} from" : "up {change} from";
      sentence = `{weight}, ${moved} ${before[0] === addDays(data.today, -1) ? "yesterday" : "{since}"}`;
    }
    facts.push([say("Weight"), say(sentence, values)]);
  } else {
    facts.push([say("Weight"), say("Not weighed in yet")]);
  }
  for (const w of data.workouts.filter((item) => item.date === data.today)) {
    const parts = [sessionName(w.summary), lengthText(w)].filter(Boolean);
    if (w.kcal_estimate && !/\(about/.test(w.summary)) parts.push(say("about {kcal} kcal", { kcal: fmt(w.kcal_estimate) }));
    facts.push([say("Workout"), parts.join(" · ")]);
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
  const change = (n) => (n == null ? "–" : `${n < 0 ? "−" : "+"}${weightText(Math.abs(n))}`);
  const aims = { kcal: fmt(t.kcal), low: fmt(t.protein_low), high: fmt(t.protein_high) };
  if (!t.chosen) $("week-sub").textContent = say("Daily averages.");
  else $("week-sub").textContent = t.protein_low
    ? say("Daily averages. Target {kcal} kcal and {low} to {high} g of protein.", aims)
    : say("Daily averages. Target {kcal} kcal.", aims);
  const rows = [
    [say("Calories"), fmt, "avg_kcal"],
    [say("Protein"), grams, "avg_protein"],
    [say("Fibre"), grams, "avg_fibre"],
    [say("Weight change"), change, "change"],
    ...(keeps("gym") ? [[say("Workouts"), (list) => String(list.length), "workouts"]] : []),
    [say("Days of food logged"), String, "logged_days"],
  ];
  const node = $("weeks");
  node.replaceChildren();
  const head = node.insertRow();
  for (const label of ["", say("This week"), say("Last week")]) {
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
  if (now.stalled === true && t.chosen) {
    const notice = document.createElement("p");
    notice.className = "notice";
    notice.textContent = say("No drop in the weekly average for two weeks: by your rule, trim 100 to 200 kcal.");
    $("week-notice").appendChild(notice);
  }
  $("week-words").replaceChildren(...[now, before].map((week) => {
    const p = document.createElement("p");
    p.textContent = week.text;
    return p;
  }));
}

// "Gym: legs and shoulders" is put together by the server from the sets, in English.
function sessionName(summary) {
  if (!turkish()) return summary;
  const words = { push: "Push", pull: "Pull", legs: "Legs", shoulders: "Delts", arms: "Arms" };
  return summary.split("; ").map((part) => {
    const days = part.match(/^Gym: ((?:push|pull|legs|shoulders|arms)(?:(?:, | and )(?:push|pull|legs|shoulders|arms))*)$/);
    if (days) return `${say("Gym")}: ${days[1].split(/, | and /).map((day) => say(words[day])).join(", ")}`;
    return part.replace(/^Gym\b/, say("Gym"));
  }).join("; ");
}

function lengthText(w) {
  const pad = (n) => String(n).padStart(2, "0");
  if (!w.minutes) return w.started && !w.ended ? say("from {start}", { start: w.started }) : "";
  const hours = Math.floor(w.minutes / 60);
  const values = { h: hours, min: hours ? pad(w.minutes % 60) : w.minutes };
  const length = hours ? say("{h} h {min} min", values) : say("{min} min", values);
  if (!w.started || !w.ended) return length;
  const times = { length, start: w.started, end: w.ended };
  return w.timing === "logged" ? say("{length}, {start} to {end} by the sets logged", times) : say("{length}, {start} to {end}", times);
}

const daysAgo = (d) => {
  const ago = Math.round((parseDay(data.today) - parseDay(d)) / 864e5);
  return ago === 0 ? say("today") : ago === 1 ? say("yesterday") : say("{n} days ago", { n: ago });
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
  button.textContent = next ? say(next.day[0].toUpperCase() + next.day.slice(1)) : say("Any day");
  button.disabled = !next;
  button.onclick = () => next && $(`gym-${next.day}`)?.scrollIntoView({ behavior: "smooth" });
  $("next-note").textContent = !next ? say("Nothing logged yet") : next.last ? say("Last done {ago}", { ago: daysAgo(next.last) }) : say("Not done yet");
  const done = weeks[0].gym_days;
  $("gym-days").replaceChildren(document.createTextNode(String(done)), make("span", "", ` ${say("of {goal}", { goal })}`));
  $("gym-pips").replaceChildren(...Array.from({ length: Math.max(goal, done) }, (_, i) => make("span", i < done ? "done" : "")));

  $("training-weeks").replaceChildren(...weeks.map((week, index) => {
    const box = make("div", "train-week");
    const heading = make("h3", "", index === 0 ? say("This week") : say("Last week"));
    heading.appendChild(make("span", "", week.gym_days === 1 ? say("{n} gym day", { n: 1 }) : say("{n} gym days", { n: week.gym_days })));
    const list = make("ul", "train-days");
    list.append(...week.days.map((day) => {
      const item = make("li", day.date === data.today ? "today" : day.date > data.today ? "ahead" : "");
      const all = [...day.gym, ...day.cardio].map((name) => say(name));
      item.setAttribute("aria-label", `${dayLabel(day.date)}: ${all.join(", ") || (day.date > data.today ? say("not yet") : say("rest"))}`);
      item.append(
        make("div", "dow", dayLabel(day.date, { weekday: "short" }).replace(".", "")),
        make("div", "dom", String(parseDay(day.date).getDate())),
        ...day.gym.map((name) => make("span", "act gym", say(name))),
        ...day.cardio.map((name) => make("span", "act", say(name))),
      );
      return item;
    }));
    box.append(heading, list);
    return box;
  }));
  legend($("training-legend"), [["box gym", null, say("Gym")], ["box", null, say("Other activity")]]);
}

// The latest gym sessions, each with its sets and a way to put it under another day.
function drawSessions() {
  const el = (tag, cls, content) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (content != null) node.textContent = content;
    return node;
  };
  const setText = (s) => {
    const load = /^assisted /.test(s.exercise) ? `−${loadText(s.weight_lb)}` : s.weight_lb > 0 ? loadText(s.weight_lb) : say("bodyweight");
    return `${s.sets} × ${s.reps}, ${load}`;
  };
  // A line for each exercise, with its sets under each other.
  const exercises = (sets) => {
    const byName = new Map();
    for (const s of sets) byName.set(s.exercise, [...(byName.get(s.exercise) || []), s]);
    const list = el("dl");
    list.append(...[...byName].map(([name, own]) => {
      const row = el("div");
      const lines = el("dd");
      lines.append(...own.map((s) => el("div", "", setText(s))));
      row.append(el("dt", "", exerciseName(name)), lines);
      return row;
    }));
    return list;
  };
  const items = data.gym.sessions.map((session) => {
    const item = el("li");
    const head = el("div", "head");
    const button = el("button", "", say("Move"));
    button.type = "button";
    button.setAttribute("aria-expanded", "false");
    head.append(el("div", "", ""), button);
    head.firstChild.append(el("strong", "", sessionName(session.summary)));
    item.append(head, el("div", "detail", [dayLabel(session.date), lengthText(session)].filter(Boolean).join(" · ")));
    if (session.sets.length) item.appendChild(exercises(session.sets));

    const form = el("form");
    form.hidden = true;
    const label = el("label", "", say("It belongs to"));
    const to = el("input");
    to.type = "date";
    to.required = true;
    to.max = data.today;
    to.value = addDays(session.date, -1);
    to.id = `move-session-${session.id}`;
    label.htmlFor = to.id;
    const go = el("button", "primary", say("Move"));
    go.type = "submit";
    form.append(label, to, go);
    button.addEventListener("click", () => {
      form.hidden = !form.hidden;
      button.setAttribute("aria-expanded", String(!form.hidden));
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      runTool("move_entries", { date: session.date, to: to.value }, $("sessions-reply"));
    });
    item.appendChild(form);
    return item;
  });
  $("sessions").replaceChildren(...items.slice(0, 2));
  $("sessions-earlier").replaceChildren(...items.slice(2));
  $("sessions-more").hidden = items.length <= 2;
  if (!data.gym.sessions.length) $("sessions").textContent = say("Nothing logged yet");
}

// The same for food, weigh-ins and notes, from a time on or up to one.
function drawMove() {
  const what = $("move-what");
  what.querySelector("[value=session]").hidden = !keeps("gym");
  const show = () => {
    $("move-time-field").hidden = what.value === "session";
    $("move-time").required = what.value !== "session";
  };
  what.onchange = show;
  show();
  // What was typed stays through a refresh.
  if (!$("move-from").value) $("move-from").value = data.today;
  if (!$("move-to").value) $("move-to").value = addDays(data.today, -1);
}

$("move-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const what = $("move-what").value;
  const args = { date: $("move-from").value, to: $("move-to").value };
  if (what !== "session") args[what] = $("move-time").value;
  runTool("move_entries", args, $("move-reply"));
});

function drawBackup() {
  const last = data.last_backup;
  const old = !last || (parseDay(data.today) - parseDay(last)) / 864e5 > 14;
  if (!last) $("backed-up").textContent = say("No backup on your computer yet");
  else if (old) $("backed-up").textContent = say("Backed up to your computer {ago}. Turn the computer on to make a new one", { ago: daysAgo(last) });
  else $("backed-up").textContent = say("Backed up to your computer {ago}", { ago: daysAgo(last) });
  $("backed-up").classList.toggle("warn", old);
}

// Exercises are kept under their English names; tr.js has each one in Turkish.
function exerciseName(name) {
  const helped = name.match(/^assisted (.+)$/);
  return helped ? say("assisted {exercise}", { exercise: say(helped[1]) }) : say(name);
}

function setText(lift) {
  if (lift.assisted) return say("{reps} reps with {weight} of help", { reps: lift.best_reps, weight: loadText(lift.best_weight) });
  if (lift.best_weight <= 0) return say("{reps} reps at bodyweight", { reps: lift.best_reps });
  return `${loadText(lift.best_weight)} × ${lift.best_reps}`;
}

// Push, pull, legs and shoulders, in the order the server gives: the biggest compound lift first.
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
    box.append(el("div", "day", say("Your note, {day}", { day: shortDay(note.date) })), el("p", "", note.text));
    return box;
  }));

  const drawLift = (lift) => {
    const box = el("div", "lift");
    const name = el("div", "name");
    name.appendChild(el("span", "", exerciseName(lift.name)));
    if (lift.status === "planned") name.appendChild(el("span", "tag", say("Planned")));
    else if (lift.estimated_max != null) name.appendChild(el("span", "", weightText(lift.estimated_max, 0)));
    box.appendChild(name);
    if (lift.goal) {
      const meter = el("div", "meter");
      const fill = el("span");
      fill.style.width = `${Math.min(100, ((lift.estimated_max || 0) / lift.goal) * 100)}%`;
      meter.appendChild(fill);
      box.appendChild(meter);
    }
    const parts = {
      logged: () => [say("Best set {set} on {day}", { set: setText(lift), day: shortDay(lift.best_date) })],
      goal: () => [say("No sets logged yet")],
      planned: () => [say("From your note, no sets logged yet")],
      "in words": () => [say("Done on {day}, not saved as sets yet", { day: shortDay(lift.last_date) })],
    }[lift.status]();
    if (lift.goal) {
      const gap = lift.goal - (lift.estimated_max || 0);
      const goal = fmt(inUnit(lift.goal));
      if (lift.estimated_max == null) parts.push(say("goal {goal}", { goal: weightText(lift.goal, 0) }));
      else if (gap > 0) parts.push(say("{gap} to your {goal} goal", { gap: weightText(gap, 0), goal }));
      else parts.push(say("your {goal} goal is reached", { goal }));
    }
    box.appendChild(el("div", "detail", parts.join(" · ")));
    return box;
  };

  const following = data.training.next && data.training.next.day;
  const groups = [["push", say("Push")], ["pull", say("Pull")], ["legs", say("Legs")], ["shoulders", say("Shoulders")], ["other", say("Other")]]
    .map(([day, title]) => [day, title, data.lifts.filter((lift) => lift.day === day)])
    .filter(([, , lifts]) => lifts.length);
  $("lifts").replaceChildren(...groups.map(([day, title, lifts]) => {
    const group = el("div", "gym-day");
    group.id = `gym-${day}`;
    const heading = el("h3");
    const label = el("div", "", title);
    if (day === following) label.appendChild(el("span", "tag", say("Next up")));
    heading.appendChild(label);
    const last = data.gym.last[day];
    if (last) heading.appendChild(el("span", "", say("Last on {day}, {ago}", { day: shortDay(last), ago: daysAgo(last) })));
    group.append(heading, ...lifts.map(drawLift));
    return group;
  }));
  if (!groups.length) $("lifts").textContent = say("No sets yet. Say: \"Bench, three sets of eight at 135.\"");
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
    const values = { kcal: fmt(source.kcal), share: Math.round((source.kcal / total) * 100), n: source.days };
    b.textContent = source.days === 1 ? say("{kcal} kcal · {share}% · {n} day", values) : say("{kcal} kcal · {share}% · {n} days", values);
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
  if (!top.length) node.textContent = say("Nothing logged yet.");
}

function drawFoods() {
  const filter = $("food-filter");
  const paint = () => {
    const wanted = filter.value.trim().toLocaleLowerCase(locale());
    const node = $("foods");
    node.replaceChildren();
    for (const food of data.foods.filter((f) => !wanted || f.name.toLocaleLowerCase(locale()).includes(wanted))) {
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
  if (!(data.meals || []).length) meals.textContent = say("None yet.");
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
  const rate = { weight: weightText(Math.abs(slope || 0)) };
  if (slope == null) parts.push(say("Too few weigh-ins yet for a weekly rate."));
  else if (Math.abs(inUnit(slope)) < 0.05) parts.push(say("Your weight is holding steady."));
  else parts.push(slope < 0 ? say("You're losing {weight} a week.", rate) : say("You're gaining {weight} a week.", rate));
  if (goal && goalLb) {
    const when = { month: "long", day: "numeric", ...(goal.slice(0, 4) === data.today.slice(0, 4) ? {} : { year: "numeric" }) };
    parts.push(say("At this rate you reach {goal} around {day}.", { goal: weightText(goalLb, 0), day: dayLabel(goal, when) }));
  }
  if (maintenance.ready) parts.push(say("You burn about {kcal} kcal a day.", { kcal: fmt(Math.round(maintenance.likely / 10) * 10) }));
  else if (turkish()) parts.push(say("Not enough yet to work out what you burn a day."));
  else parts.push(`Not enough yet to work out what you burn a day: ${maintenance.reason}.`);
  return parts.join(" ");
}

function drawWeight() {
  const container = $("weight-chart");
  container.replaceChildren();
  const w = data.weights;
  // The chart is drawn in the owner's unit throughout.
  const points = w.points.map(([d, lb]) => ({ d, value: inUnit(lb) }));
  const rolling = new Map(w.rolling.map(([d, lb]) => [d, inUnit(lb)]));
  const goalLb = data.targets.goal_kg ? data.targets.goal_kg * 2.20462 : null;
  const last = points[points.length - 1];
  if (last) {
    const left = goalLb ? rolling.get(last.d) - inUnit(goalLb) : null;
    const values = { average: `${fmt1(rolling.get(last.d))} ${unit()}`, goal: goalLb && weightText(goalLb, 0), left: fmt1(left) };
    if (!goalLb) $("weight-sub").textContent = say("Morning weigh-ins. 7-day average {average}.", values);
    else if (left > 0) $("weight-sub").textContent = say("Morning weigh-ins. 7-day average {average}; goal {goal}, {left} to go.", values);
    else $("weight-sub").textContent = say("Morning weigh-ins. 7-day average {average}; the {goal} goal is reached.", values);
  } else {
    $("weight-sub").textContent = say("No morning weigh-ins yet.");
  }
  $("weight-progress").textContent = last ? weightSummary(goalLb) : "";
  $("weight-notes").replaceChildren();
  legend($("weight-legend"), [["dot", css("--series-1"), say("Morning weigh-in")], ["line", css("--series-2"), say("7-day average")], ["dot", css("--muted"), say("Note, listed below")]]);
  table($("weight-table"), [[say("Date"), false], [say("Weigh-in ({unit})", { unit: unit() }), true], [say("7-day average"), true]],
    points.map((p) => [dayLabel(p.d), fmt1(p.value), fmt1(rolling.get(p.d))]));
  if (!points.length) return;

  const width = Math.max(280, container.clientWidth);
  const height = 220;
  const m = { left: 40, right: 44, top: 22, bottom: 24 };
  const first = points[0].d;
  const end = data.today > last.d ? data.today : last.d;
  const days = Math.max(6, (parseDay(end) - parseDay(first)) / 864e5);
  const values = points.map((p) => p.value);
  const lo = Math.floor(Math.min(...values) - 0.5);
  const hi = Math.ceil(Math.max(...values) + 0.5);
  const x = (d) => m.left + ((parseDay(d) - parseDay(first)) / 864e5 / days) * (width - m.left - m.right);
  const y = (value) => m.top + (1 - (value - lo) / (hi - lo)) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": say("Morning weight and its 7-day average") }, container);

  for (const tick of niceTicks(lo, hi, 4)) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: "grid-line" }, root);
    text(root, m.left - 6, y(tick) + 4, tick.toLocaleString(locale()), "axis-label", "end");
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
    svg("circle", { cx: x(p.d), cy: y(p.value), r: 4.5, fill: css("--series-1"), stroke: css("--surface"), "stroke-width": 2 }, root);
  }
  const lastAvg = rolling.get(last.d);
  if (lastAvg != null) text(root, x(last.d) + 8, y(lastAvg) + 4, fmt1(lastAvg), "label");

  // Notes along the top: things that move the scale.
  const notes = [...data.events.map((e) => ({ d: e.date, text: e.short })), ...data.salty_days.map((s) => ({ d: s.date, text: say("Salty: {foods}", { foods: s.foods.join(", ") }) }))]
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
      if (point) tipRow(t, css("--series-1"), `${fmt1(point.value)} ${unit()}`, say("weigh-in"));
      if (rolling.has(d)) tipRow(t, css("--series-2"), `${fmt1(rolling.get(d))} ${unit()}`, say("7-day average"));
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
  const target = dailyTarget();
  const byDay = new Map(data.days.map((d) => [d.date, d]));
  const firstLogged = data.days.find((d) => d.entries)?.date || data.today;
  const monthAgo = addDays(data.today, -27);
  const weekAgo = addDays(data.today, -6);
  const from = firstLogged < monthAgo ? monthAgo : firstLogged > weekAgo ? weekAgo : firstLogged;
  const days = [];
  for (let d = from; d <= data.today; d = addDays(d, 1)) days.push(d);
  $("kcal-title").textContent = from === monthAgo
    ? say("Calories, last four weeks")
    : say("Calories since {day}", { day: dayLabel(from, { month: "long", day: "numeric" }) });
  const logged = days.filter((d) => byDay.get(d)?.entries);
  const avg = logged.length ? logged.reduce((s, d) => s + byDay.get(d).kcal, 0) / logged.length : null;
  const averages = { n: logged.length, average: fmt(avg), target: fmt(target) };
  if (!logged.length) $("kcal-sub").textContent = say("Nothing logged in the last four weeks.");
  else if (!target) $("kcal-sub").textContent = logged.length === 1 ? say("{n} day logged, averaging {average}.", averages) : say("{n} days logged, averaging {average}.", averages);
  else if (logged.length === 1) $("kcal-sub").textContent = say("{n} day logged, averaging {average} against {target}.", averages);
  else $("kcal-sub").textContent = say("{n} days logged, averaging {average} against {target}.", averages);
  legend($("kcal-legend"), [
    ["swatch", css("--series-1"), say("Logged (estimates rounded up)")], ["tick", null, say("Likely range")],
    ...(target ? [["line", css("--ink-2"), say("Target {kcal}", { kcal: fmt(target) })]] : []),
  ]);
  table($("kcal-table"), [[say("Date"), false], [say("Logged"), true], [say("Likely"), true], [say("Protein (g)"), true]],
    logged.map((d) => {
      const r = byDay.get(d);
      return [dayLabel(d), fmt(r.kcal), r.likely_low === r.likely_high ? fmt(r.likely_low) : `${fmt(r.likely_low)}–${fmt(r.likely_high)}`, fmt(r.protein_g)];
    }));

  const width = Math.max(280, container.clientWidth);
  const height = 220;
  const m = { left: 40, right: 12, top: 16, bottom: 24 };
  const max = Math.max(target ? target * 1.2 : 1000, ...logged.map((d) => byDay.get(d).kcal));
  const ticks = niceTicks(0, max, 4);
  const top = Math.max(max, ticks[ticks.length - 1]); // the last tick can be below the highest day
  const band = (width - m.left - m.right) / days.length;
  const barW = Math.min(24, Math.max(3, band - 2));
  const y = (v) => m.top + (1 - v / top) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": target ? say("Calories per day against the target") : say("Calories per day") }, container);
  for (const tick of ticks) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: tick === 0 ? "base-line" : "grid-line" }, root);
    text(root, m.left - 6, y(tick) + 4, turkish() ? fmt(tick) : tick >= 1000 ? `${tick / 1000}K` : String(tick), "axis-label", "end");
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
        tipRow(t, css("--series-1"), fmt(r.kcal), say("logged"));
        if (r.likely_low !== r.kcal || r.likely_high !== r.kcal) tipRow(t, css("--ink-2"), `${fmt(r.likely_low)}–${fmt(r.likely_high)}`, say("likely"));
        if (r.protein_g != null) tipRow(t, null, `${fmt(r.protein_g)} g`, say("protein"));
      });
    };
    const hide = () => { bar.classList.remove("active"); tip.hide(); };
    hit.addEventListener("pointerenter", show);
    hit.addEventListener("pointerleave", hide);
    hit.addEventListener("focus", show);
    hit.addEventListener("blur", hide);
  });
  // The target, drawn last so it reads over the bars. Its label is in the legend, clear of them.
  if (target) svg("line", { x1: m.left, x2: width - m.right, y1: y(target), y2: y(target), class: "ref-line" }, root);
}

// --- logging from the page --------------------------------------------------------

// The server answers in English, for the model to pass on; here the page says it itself.
function replyInTurkish(name, result) {
  if (name === "log_food") {
    if (result.error) return say("Not logged. If it isn't in your food list, add the calories: Apple: 95");
    return say("Logged: {items}.", { items: result.data.logged.map((item) => `${item.text}, ${fmt(item.kcal)} kcal`).join("; ") });
  }
  if (name === "move_entries") return result.error ? say("Nothing moved. Check the days and the time.") : say("Moved.");
  return result.error ? say("That didn't work.") : say("Removed.");
}

async function runTool(name, args, reply = $("log-reply")) {
  reply.classList.remove("error");
  reply.textContent = "…";
  try {
    const result = await api("/api/tool", { method: "POST", body: JSON.stringify({ name, arguments: args }) });
    reply.textContent = turkish() ? replyInTurkish(name, result) : result.text;
    reply.classList.toggle("error", !!result.error);
    await load();
  } catch (error) {
    reply.textContent = error.message === "token" ? say("The token stopped working.") : say("Couldn't reach the tracker ({error}).", { error: error.message });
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
