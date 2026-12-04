// The Weight tab: the chart, the long plan and the waist.
"use strict";

// "Jan 4", and with its year when that isn't this one.
const farDay = (d, month = "long") => dayLabel(d, { month, day: "numeric", ...(d.slice(0, 4) === data.today.slice(0, 4) ? {} : { year: "numeric" }) });

function weightSummary() {
  const { slope_lb_week: slope, goals, maintenance } = data.weights;
  const parts = [];
  const rate = { weight: weightText(Math.abs(slope || 0)) };
  if (slope == null) parts.push(say("Too few weigh-ins yet for a weekly rate."));
  else if (Math.abs(inUnit(slope)) < 0.05) parts.push(say("Your weight is holding steady."));
  else parts.push(slope < 0 ? say("You're losing {weight} a week.", rate) : say("You're gaining {weight} a week.", rate));
  const coming = goals.filter((goal) => goal.date).map((goal) => say("{goal} around {day}", { goal: weightText(goal.lb, 0), day: farDay(goal.date) }));
  if (coming.length) parts.push(say("At this rate you reach {goals}.", { goals: coming.join(say(" and ")) }));
  if (maintenance.ready && maintenance.settled) parts.push(say("You burn about {kcal} kcal a day.", { kcal: fmt(Math.round(maintenance.likely / 10) * 10) }));
  else if (maintenance.ready && maintenance.days >= 28) parts.push(say("You burn {low} to {high} kcal a day, still settling: it needs more morning weigh-ins.", { low: fmt(maintenance.low), high: fmt(maintenance.high) }));
  else if (maintenance.ready) parts.push(say("You burn {low} to {high} kcal a day, still settling: {n} of 28 days of data, without the first week of the cut.", { low: fmt(maintenance.low), high: fmt(maintenance.high), n: maintenance.days }));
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
  const goals = w.goals;
  const goalLb = goals.length ? goals[0].lb : null;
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
  $("weight-progress").textContent = last ? weightSummary() : "";
  $("weight-notes").replaceChildren();
  legend($("weight-legend"), [["dot", css("--series-1"), say("Morning weigh-in")], ["line", css("--series-2"), say("7-day average")], ...(goals.length ? [["line goal", null, say("Goal")]] : []), ["dot", css("--muted"), say("Note, listed below")]]);
  table($("weight-table"), [[say("Date"), false], [say("Weigh-in ({unit})", { unit: unit() }), true], [say("7-day average"), true]],
    points.map((p) => [dayLabel(p.d), fmt1(p.value), fmt1(rolling.get(p.d))]));
  if (!points.length) return;

  const width = Math.max(280, container.clientWidth);
  // A goal that is a long way off would press the weigh-ins flat.
  const near = goals.map((goal) => ({ ...goal, value: inUnit(goal.lb) })).filter((goal, i) => i === 0 || last.value - goal.value < inUnit(25));
  const height = near.length ? 280 : 220;
  const m = { left: 40, right: 44, top: 22, bottom: 24 };
  const first = points[0].d;
  const end = data.today > last.d ? data.today : last.d;
  const days = Math.max(6, (parseDay(end) - parseDay(first)) / 864e5);
  const values = points.map((p) => p.value);
  const lo = Math.floor(Math.min(...values, ...near.map((goal) => goal.value)) - 0.5);
  const hi = Math.ceil(Math.max(...values, ...near.map((goal) => goal.value)) + 0.5);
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

  for (const goal of near) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(goal.value), y2: y(goal.value), class: "goal-line" }, root);
    const when = goal.date ? say("{goal}, around {day}", { goal: weightText(goal.lb, 0), day: farDay(goal.date, "short") }) : goal.reached ? say("{goal}, reached", { goal: weightText(goal.lb, 0) }) : weightText(goal.lb, 0);
    text(root, m.left + 4, y(goal.value) - 6, when, "label");
  }

  // Dots that would run into each other get smaller: the line is what is read then.
  const room = (width - m.left - m.right) / days;
  const dot = room > 10 ? 4.5 : Math.max(2, room * 0.45);
  for (const p of points) {
    svg("circle", { cx: x(p.d), cy: y(p.value), r: dot, fill: css("--series-1"), stroke: css("--surface"), "stroke-width": room > 10 ? 2 : 0.75, "fill-opacity": room > 10 ? 1 : 0.75 }, root);
  }
  const avg = points.filter((p) => rolling.has(p.d)).map((p) => [x(p.d), y(rolling.get(p.d))]);
  if (avg.length > 1) {
    svg("polyline", { points: avg.map((p) => p.join(",")).join(" "), fill: "none", stroke: css("--series-2"), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, root);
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

// --- the long plan -----------------------------------------------------------------

// A cut to a weight, then holding it, and the date it is all for, from top to bottom.
function drawPhases() {
  if (writing("phases")) return;
  const { phases, milestone, weeks_away: away, weeks_to_spare: spare, reached } = data.plan;
  const current = phases[data.plan.current];
  const average = data.weights.rolling.length ? data.weights.rolling[data.weights.rolling.length - 1][1] : null;
  const list = el("ol", "timeline");
  const step = (cls, when, title, detail) => {
    const item = el("li", cls);
    item.append(el("div", "when", when), el("div", "what", title));
    if (detail) item.lastChild.appendChild(el("div", "detail", detail));
    list.appendChild(item);
  };
  const eats = (phase) => [
    phase.kcal ? say("{kcal} kcal a day", { kcal: fmt(phase.kcal) }) : "",
    phase.low && phase.high ? say("{low} to {high} is fine", { low: fmt(phase.low), high: fmt(phase.high) }) : "",
  ].filter(Boolean).join(", ");
  const name = (phase) => phase.kind === "cut"
    ? (phase.goal_lb ? say("Cut to {goal}", { goal: weightText(phase.goal_lb, 0) }) : say("Cut"))
    : (phase.goal_lb ? say("Hold {goal}", { goal: weightText(phase.goal_lb, 0) }) : say("Maintenance"));
  const cutGoal = data.weights.goals.find((goal) => current?.kind === "cut" && current.goal_lb && Math.abs(goal.lb - current.goal_lb) < 0.1);
  for (const phase of phases.filter((p) => p.started)) {
    const now = phase === current;
    step(now ? "now" : "done", farDay(phase.started, "short"), name(phase), [eats(phase), now && average ? say("now {weight}", { weight: weightText(average) }) : ""].filter(Boolean).join(" · "));
  }
  for (const phase of phases.filter((p) => !p.started)) {
    const after = cutGoal?.date ? say("around {day}", { day: farDay(cutGoal.date, "short") }) : say("after that");
    step("", after, name(phase), eats(phase));
  }
  if (milestone) {
    const detail = [say("{n} weeks away", { n: away })];
    if (spare != null) detail.push(spare >= 0 ? say("{n} weeks to spare at this rate", { n: spare }) : say("{n} weeks too soon at this rate", { n: -spare }));
    step(spare != null && spare < 0 ? "flag late" : "flag", turkish() ? farDay(milestone.date, "short") : milestone.said, milestone.name || say("Milestone"), detail.join(" · "));
  }

  const buttons = el("div", "buttons");
  const waiting = phases.find((phase) => phase.kind === "maintain" && !phase.started);
  if (waiting) {
    // It changes the daily target, so it asks once more.
    const start = button(say("Start maintenance"), reached ? "primary" : "small", () => {
      if (start.dataset.sure) { runTool("set_phase", { kind: "maintain", start: "today" }, $("phases-reply")); return; }
      start.dataset.sure = "1";
      start.textContent = say("Switch to {kcal} kcal today?", { kcal: fmt(waiting.kcal) });
      setTimeout(() => { delete start.dataset.sure; start.textContent = say("Start maintenance"); }, 5000);
    });
    buttons.appendChild(start);
  }
  buttons.appendChild(button(phases.length || milestone ? say("Change") : say("Write one"), "small", editPhases));
  $("phases").replaceChildren(
    ...(reached && waiting ? [el("p", "verdict good", say("The week's average has reached the goal. Time to start maintenance."))] : []),
    phases.length || milestone ? list : el("p", "sub", say("None yet. A cut to a weight, maintenance after it, and the date it is for.")),
    buttons,
  );
}

function editPhases() {
  const { phases, milestone } = data.plan;
  const current = phases[data.plan.current];
  const cut = phases.find((p) => p.kind === "cut" && (!p.started || p === current));
  const hold = phases.find((p) => p.kind === "maintain" && (!p.started || p === current));
  const number = (value) => { const node = box("input", value ?? "", "number"); node.inputMode = "decimal"; node.step = "any"; return node; };
  const goal = number(cut?.goal_lb ? Math.round(inUnit(cut.goal_lb) * 10) / 10 : "");
  const cutKcal = number(cut?.kcal);
  if (!cut && dailyTarget()) cutKcal.placeholder = dailyTarget(); // not filled in: nobody asked for a cut yet
  const [kcal, low, high] = [hold?.kcal, hold?.low, hold?.high].map(number);
  const day = box("input", milestone?.said || "", "text");
  day.placeholder = "2027-06-12";
  const name = box("input", milestone?.name || "", "text");
  const form = el("form", "editing stacked");
  form.append(
    field(say("Cut to ({unit})", { unit: unit() }), goal), field(say("Calories in the cut"), cutKcal),
    field(say("Calories in maintenance"), kcal, true), field(say("Fine from"), low), field(say("Fine up to"), high),
    field(say("Milestone, a day or a month"), day), field(say("What it is"), name),
  );
  const row = el("div", "buttons");
  row.append(button(say("Save"), "primary"), button(say("Cancel"), "", () => { form.classList.remove("editing"); drawPhases(); }));
  form.appendChild(row);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const value = (node) => (node.value === "" ? undefined : Number(node.value));
    const changed = (node) => node.value !== node.dataset.was && value(node) !== undefined;
    const calls = [];
    if (changed(goal) || changed(cutKcal)) {
      calls.push({ kind: "cut", goal_weight: value(goal), unit: unit(), kcal: value(cutKcal), ...(phases.some((p) => p.started) ? {} : { start: "today" }) });
    }
    if (changed(kcal) || changed(low) || changed(high)) calls.push({ kind: "maintain", kcal: value(kcal), kcal_low: value(low), kcal_high: value(high) });
    if (day.value.trim() && (day.value.trim() !== (milestone?.said || "") || name.value.trim() !== (milestone?.name || ""))) {
      calls.push(day.value.trim() === milestone?.said ? { milestone_name: name.value.trim() } : { milestone_date: day.value.trim(), milestone_name: name.value.trim() || undefined });
    } else if (milestone && !day.value.trim()) calls.push({ clear: ["milestone"] });
    if (!calls.length) { form.classList.remove("editing"); drawPhases(); }
    for (const [i, args] of calls.entries()) if (!(await runTool("set_phase", args, $("phases-reply"), i === calls.length - 1 ? form : null))) return;
  });
  for (const node of [goal, cutKcal, kcal, low, high]) node.dataset.was = node.value;
  $("phases").replaceChildren(form);
}

// --- sleep --------------------------------------------------------------------------

const hoursText = (hours) => {
  const minutes = Math.round(hours * 60);
  return say("{h} h {min} min", { h: Math.floor(minutes / 60), min: String(minutes % 60).padStart(2, "0") });
};

function nightText(night) {
  const parts = [hoursText(night.hours)];
  if (night.asleep && night.awake) parts.push(`${night.asleep}–${night.awake}`);
  if (night.feel) parts.push(say("felt {n} of 5", { n: night.feel }));
  return parts.join(" · ");
}

// Hours a night as columns, once there are a few of them. A night belongs to the day they woke up.
function drawSleep() {
  const { nights, week, last_week: before } = data.sleep;
  $("sleep-card").hidden = nights.length < 3;
  if (nights.length < 3) return;
  const usual = week.nights >= 3 ? week : before.nights ? before : week;
  $("sleep-sub").textContent = usual.asleep && usual.awake
    ? say("{n} nights, averaging {hours}. Usually from {asleep} to {awake}.", { n: usual.nights, hours: hoursText(usual.hours), asleep: usual.asleep, awake: usual.awake })
    : say("{n} nights, averaging {hours}.", { n: usual.nights, hours: hoursText(usual.hours) });
  const container = $("sleep-chart");
  container.replaceChildren();
  const from = [nights[0].date, addDays(data.today, -27)].sort()[1];
  const days = [];
  for (let d = from; d <= data.today; d = addDays(d, 1)) days.push(d);
  while (days.length < 7) days.unshift(addDays(days[0], -1));
  const byDay = new Map(nights.map((night) => [night.date, night]));
  const width = Math.max(280, container.clientWidth);
  const height = 180;
  const m = { left: 30, right: 12, top: 12, bottom: 24 };
  const top = Math.max(9, ...nights.map((night) => night.hours));
  const band = (width - m.left - m.right) / days.length;
  const barW = Math.min(24, Math.max(3, band - 2));
  const y = (v) => m.top + (1 - v / top) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": say("Hours of sleep a night") }, container);
  for (const tick of [0, 4, 8]) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: tick ? "grid-line" : "base-line" }, root);
    text(root, m.left - 6, y(tick) + 4, `${tick} ${say("h")}`, "axis-label", "end");
  }
  const tip = tooltip(container);
  days.forEach((d, i) => {
    const fromEnd = days.length - 1 - i;
    if (i % 7 === 0 ? fromEnd === 0 || fromEnd > 2 : fromEnd === 0) text(root, m.left + band * (i + 0.5), height - 6, dayLabel(d, { month: "short", day: "numeric" }), "axis-label", "middle");
    const night = byDay.get(d);
    if (!night) return;
    const cx = m.left + band * (i + 0.5);
    const bar = svg("path", { d: columnPath(cx - barW / 2, y(night.hours), barW, y(0) - y(night.hours)), fill: css("--series-1"), class: "bar" }, root);
    const hit = svg("rect", { x: m.left + band * i, y: m.top, width: band, height: height - m.top - m.bottom, class: "hit", tabindex: 0, "aria-label": `${dayLabel(d)}: ${nightText(night)}` }, root);
    const show = () => {
      bar.classList.add("active");
      const scale = container.clientWidth / width;
      tip.show(cx * scale, y(night.hours) * scale, (t) => { tipLine(t, "t-date", dayLabel(d)); tipRow(t, css("--series-1"), hoursText(night.hours), ""); if (night.asleep || night.feel) tipLine(t, "t-note", nightText(night).split(" · ").slice(1).join(" · ")); });
    };
    const hide = () => { bar.classList.remove("active"); tip.hide(); };
    for (const [event, act] of [["pointerenter", show], ["focus", show], ["pointerleave", hide], ["blur", hide]]) hit.addEventListener(event, act);
  });
}

// --- the waist ------------------------------------------------------------------------

function drawWaist() {
  const { points, bmi, ratio, half_height_cm: half, next_from: next, due } = data.waist;
  const last = points[points.length - 1];
  const fmt2 = (n) => n.toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const tiles = [
    [say("Waist"), last ? `${fmt1(last[1])} cm` : "–", half ? say("under {half} cm is half your height", { half: fmt1(half) }) : ""],
    [say("Waist to height"), ratio ? fmt2(ratio) : "–", say("best under 0.5")],
    [say("BMI"), bmi ? fmt1(bmi) : "–", bmi ? say("18.5 to 25 is the usual range") : say("needs your height")],
  ];
  $("waist-tiles").replaceChildren(...tiles.map(([label, value, note]) => {
    const tile = el("div", "tile");
    tile.append(el("div", "label", label), el("div", "value", value), el("div", "note", note));
    return tile;
  }));
  if (!last) $("waist-note").textContent = say("Measure at the navel every two to four weeks, not daily. Say: \"My waist is 90 centimetres.\"");
  else if (due) $("waist-note").textContent = say("The last one was {ago}: time for the next.", { ago: daysAgo(last[0]) });
  else $("waist-note").textContent = data.today < next ? say("The next one makes sense from {day}.", { day: dayLabel(next, { month: "long", day: "numeric" }) }) : say("The last one was {ago}.", { ago: daysAgo(last[0]) });

  const container = $("waist-chart");
  container.replaceChildren();
  if (points.length < 2) return;
  lineChart(container, points.map(([d, cm]) => ({ d, value: cm, label: `${fmt1(cm)} cm` })), {
    title: say("The waist over time"), reference: half ? { value: half, label: say("half your height") } : null, show: fmt1,
  });
}

$("waist-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("waist-value");
  if (!input.value) return;
  if (await runTool("log_waist", { waist: Number(input.value), unit: $("waist-unit").value }, $("waist-reply"))) input.value = "";
});

// --- a small line over time, for the waist and for each lift --------------------------------

// points: [{ d, value, label }]. reference: a line to get over or under, with its name.
function lineChart(container, points, { title, reference = null, show = fmt, height = 150 }) {
  const width = Math.max(240, container.clientWidth);
  const m = { left: 36, right: 40, top: 18, bottom: 22 };
  const values = [...points.map((p) => p.value), ...(reference ? [reference.value] : [])];
  const pad = Math.max((Math.max(...values) - Math.min(...values)) * 0.12, 1);
  const [lo, hi] = [Math.min(...values) - pad, Math.max(...values) + pad];
  const first = points[0].d;
  const span = Math.max(1, (parseDay(points[points.length - 1].d) - parseDay(first)) / 864e5);
  const x = (d) => m.left + ((parseDay(d) - parseDay(first)) / 864e5 / span) * (width - m.left - m.right);
  const y = (v) => m.top + (1 - (v - lo) / (hi - lo)) * (height - m.top - m.bottom);
  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": title }, container);
  for (const tick of niceTicks(lo, hi, 3)) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(tick), y2: y(tick), class: "grid-line" }, root);
    text(root, m.left - 6, y(tick) + 4, tick.toLocaleString(locale()), "axis-label", "end");
  }
  for (const [d, anchor] of [[first, "start"], [points[points.length - 1].d, "end"]]) {
    text(root, anchor === "start" ? m.left : width - m.right, height - 5, dayLabel(d, { month: "short", day: "numeric" }), "axis-label", anchor);
  }
  if (reference) {
    svg("line", { x1: m.left, x2: width - m.right, y1: y(reference.value), y2: y(reference.value), class: "goal-line" }, root);
    text(root, m.left + 4, y(reference.value) - 5, reference.label, "label");
  }
  svg("polyline", { points: points.map((p) => `${x(p.d)},${y(p.value)}`).join(" "), fill: "none", stroke: css("--series-1"), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, root);
  for (const p of points) svg("circle", { cx: x(p.d), cy: y(p.value), r: 4.5, fill: css("--series-1"), stroke: css("--surface"), "stroke-width": 2 }, root);
  const last = points[points.length - 1];
  text(root, x(last.d) + 8, y(last.value) + 4, show(last.value), "label");

  const tip = tooltip(container);
  const hit = svg("rect", { x: 0, y: 0, width, height, class: "hit", tabindex: 0 }, root);
  let at = points.length - 1;
  const point = () => {
    const scale = container.clientWidth / width;
    tip.show(x(points[at].d) * scale, y(points[at].value) * scale, (t) => {
      tipLine(t, "t-date", dayLabel(points[at].d));
      tipRow(t, css("--series-1"), show(points[at].value), "");
      if (points[at].label) tipLine(t, "t-note", points[at].label);
    });
  };
  hit.addEventListener("pointermove", (event) => {
    const frame = root.getBoundingClientRect();
    const px = ((event.clientX - frame.left) / frame.width) * width;
    at = points.reduce((best, p, i) => (Math.abs(x(p.d) - px) < Math.abs(x(points[best].d) - px) ? i : best), 0);
    point();
  });
  hit.addEventListener("pointerleave", () => tip.hide());
  hit.addEventListener("focus", point);
  hit.addEventListener("blur", () => tip.hide());
  hit.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    at = Math.max(0, Math.min(points.length - 1, at + (event.key === "ArrowLeft" ? -1 : 1)));
    point();
  });
}
