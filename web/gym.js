// The Gym tab: what is next, the plan, the sessions and the lifts.
"use strict";

// "Gym: legs and shoulders" is put together by the server from the sets, in English.
function sessionName(summary) {
  if (!turkish()) return summary;
  const words = { push: "Push", pull: "Pull", legs: "Legs", shoulders: "Delts", arms: "Arms", chest: "Chest", back: "Back" };
  return summary.split("; ").map((part) => {
    const days = part.match(/^Gym: ((?:push|pull|legs|shoulders|arms|chest|back)(?:(?:, | and )(?:push|pull|legs|shoulders|arms|chest|back))*)$/);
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

// One line of sets: "3 × 8, 135 lb", with what they were when they weren't working sets.
function runLine(exercise, run) {
  const load = /^assisted /.test(exercise) ? `−${loadText(run.lb)}` : run.lb > 0 ? loadText(run.lb) : say("bodyweight");
  const line = el("div", run.kind ? "side" : "", `${run.n} × ${run.reps}, ${load}`);
  if (run.kind) line.prepend(el("span", "kind", run.kind === "drop" ? say("drop set") : say("warm-up")));
  return line;
}

// "205 lb, 3 × 12 (95 a side)"
function nextText(machine) {
  const parts = [];
  if (machine.next_lb != null) parts.push(loadText(machine.next_lb));
  if (machine.next_reps) parts.push(machine.next_sets ? `${machine.next_sets} × ${machine.next_reps}` : say("{n} reps", { n: machine.next_reps }));
  let sentence = parts.join(", ");
  const side = machine.next_lb != null && machine.start_lb != null ? (machine.next_lb - machine.start_lb) / 2 : 0;
  if (side > 0) sentence += ` (${say("{plates} a side", { plates: loadText(side) })})`;
  return [sentence, machine.next_note].filter(Boolean).join(", ");
}

function machineText(machine) {
  const parts = [machine.machine];
  if (machine.start_lb) parts.push(say("{weight} empty", { weight: loadText(machine.start_lb) }));
  else if (machine.start_lb === 0) parts.push(say("the machine itself isn't counted"));
  parts.push(machine.note);
  return parts.filter(Boolean).join(", ");
}

// Which day comes next, how many this week, and what each day of the last two weeks was.
function drawTraining() {
  const { next, weeks, goal } = data.training;
  // A split is in the owner's own words; without one, the day is push, pull or legs.
  const name = next && (next.step ? next.day : say(next.day[0].toUpperCase() + next.day.slice(1)));
  const nextDay = $("next-day");
  nextDay.textContent = next ? name[0].toUpperCase() + name.slice(1) : say("Any day");
  nextDay.classList.toggle("long", !!name && name.length > 9);
  nextDay.disabled = !next;
  nextDay.onclick = () => next && $(`gym-${next.groups[0]}`)?.scrollIntoView({ behavior: "smooth" });
  const last = !next ? say("Nothing logged yet") : next.last ? say("Last done {ago}", { ago: daysAgo(next.last) }) : say("Not done yet");
  $("next-note").textContent = next?.step ? `${say("Day {n} of {of}", { n: next.step, of: next.of })} · ${last}` : last;
  const done = weeks[0].gym_days;
  $("gym-days").replaceChildren(document.createTextNode(String(done)), el("span", "", ` ${say("of {goal}", { goal })}`));
  $("gym-pips").replaceChildren(...Array.from({ length: Math.max(goal, done) }, (_, i) => el("span", i < done ? "done" : "")));

  $("training-weeks").replaceChildren(...weeks.map((week, index) => {
    const box = el("div", "train-week");
    const heading = el("h3", "", index === 0 ? say("This week") : say("Last week"));
    heading.appendChild(el("span", "", week.gym_days === 1 ? say("{n} gym day", { n: 1 }) : say("{n} gym days", { n: week.gym_days })));
    const list = el("ul", "train-days");
    list.append(...week.days.map((day) => {
      const item = el("li", day.date === data.today ? "today" : day.date > data.today ? "ahead" : "");
      const all = [...day.gym, ...day.cardio].map((name) => say(name));
      item.setAttribute("aria-label", `${dayLabel(day.date)}: ${all.join(", ") || (day.date > data.today ? say("not yet") : say("rest"))}`);
      item.append(
        el("div", "dow", dayLabel(day.date, { weekday: "short" }).replace(".", "")),
        el("div", "dom", String(parseDay(day.date).getDate())),
        ...day.gym.map((name) => el("span", "act gym", say(name))),
        ...day.cardio.map((name) => el("span", "act", say(name))),
      );
      return item;
    }));
    box.append(heading, list);
    return box;
  }));
  legend($("training-legend"), [["box gym", null, say("Gym")], ["box", null, say("Other activity")]]);
}

// The standing plan, changed where it stands: the days in their order, and the rules around them.
function drawPlan() {
  if (writing("plan")) return;
  const { text: words, split } = data.gym.plan;
  const next = data.training.next?.step ? data.training.next : null;
  const days = el("ol", "split");
  split.forEach((name, i) => {
    const item = el("li", next && next.step === i + 1 ? "next" : "");
    item.append(el("span", "", name), el("span", "when", next && next.step === i + 1 ? say("next") : next?.dates[i] ? daysAgo(next.dates[i]) : "–"));
    days.appendChild(item);
  });
  const edit = () => {
    const plan = box("textarea", words || "");
    plan.rows = 5;
    const order = box("textarea", split.join("\n"));
    order.rows = Math.max(3, split.length);
    const following = choice([["", say("the one after the last one done")], ...split.map((name, i) => [name, `${i + 1}. ${name}`])], "");
    const form = el("form", "editing stacked");
    form.append(field(say("The days, one on each line"), order, true), ...(split.length ? [field(say("Next"), following, true)] : []), field(say("Rules and aims"), plan, true));
    const row = el("div", "buttons");
    row.append(button(say("Save"), "primary"), button(say("Cancel"), "", () => { form.classList.remove("editing"); drawPlan(); }));
    form.appendChild(row);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const wanted = order.value.split("\n").map((name) => name.trim()).filter(Boolean);
      const args = { clear: [] };
      if (wanted.join("\n") !== split.join("\n")) wanted.length ? (args.split = wanted) : args.clear.push("split");
      if (plan.value.trim() !== (words || "")) plan.value.trim() ? (args.plan = plan.value.trim()) : args.clear.push("plan");
      if (following.value && !args.split) args.next = following.value;
      runTool("training_plan", args, $("plan-reply"), form);
    });
    $("plan").replaceChildren(form);
    order.focus();
  };
  const change = button(words || split.length ? say("Change") : say("Write one"), "small", edit);
  $("plan").replaceChildren(
    ...(split.length ? [days] : []), ...(words ? [el("p", "words", words)] : []),
    ...(words || split.length ? [] : [el("p", "sub", say("None yet. Say your split and your rules, or write them here."))]), change,
  );
}

// The latest gym sessions, each with its sets and a way to put it under another day.
function drawSessions() {
  // A line for each exercise, with its sets under each other.
  const exercises = (sets, bests) => {
    const byName = new Map();
    for (const s of sets) byName.set(s.exercise, [...(byName.get(s.exercise) || []), s]);
    const list = el("dl");
    list.append(...[...byName].map(([name, own]) => {
      const row = el("div");
      const lines = el("dd");
      lines.append(...own.flatMap((s) => s.runs.map((run) => runLine(name, run))));
      const title = el("dt", "", exerciseName(name));
      if (bests.includes(name)) title.append(" ", el("span", "badge", say("New best")));
      row.append(title, lines);
      return row;
    }));
    return list;
  };
  const items = data.gym.sessions.map((session) => {
    const item = el("li");
    const head = el("div", "head");
    const move = button(say("Move"), "", () => {
      form.hidden = !form.hidden;
      move.setAttribute("aria-expanded", String(!form.hidden));
    });
    move.setAttribute("aria-expanded", "false");
    head.append(el("div", "", ""), move);
    head.firstChild.append(el("strong", "", sessionName(session.summary)));
    item.append(head, el("div", "detail", [dayLabel(session.date), lengthText(session)].filter(Boolean).join(" · ")));
    if (session.sets.length) item.appendChild(exercises(session.sets, session.bests));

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
    form.append(label, to, button(say("Move"), "primary"));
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

// What opens under a lift: how it moved, and a form for the machine and the weight for next time.
function fillLift(node, lift) {
  node.replaceChildren();
  const moved = (lift.history || []).filter((point) => point.max != null);
  if (moved.length > 1) {
    const chart = el("div", "chart");
    node.append(el("p", "sub", say("The most you could likely lift once, by session.")), chart);
    lineChart(chart, moved.map((point) => ({ d: point.date, value: inUnit(point.max), label: `${loadText(point.lb)} × ${point.reps}` })), {
      title: say("Estimated max of {exercise} over time", { exercise: exerciseName(lift.name) }),
      reference: lift.goal ? { value: inUnit(lift.goal), label: say("goal {goal}", { goal: weightText(lift.goal, 0) }) } : null,
    });
  } else if (lift.history?.length > 1) {
    const list = el("dl", "past");
    for (const point of [...lift.history].reverse()) {
      const row = el("div");
      row.append(el("dt", "", dayLabel(point.date, { month: "short", day: "numeric" })), el("dd", "", `${point.reps} × ${point.lb > 0 ? loadText(point.lb) : say("bodyweight")}`));
      list.appendChild(row);
    }
    node.appendChild(list);
  }
  const on = lift.machine || {};
  if (machineText(on)) node.appendChild(el("p", "sub", machineText(on)));
  const shown = (lb) => (lb == null ? "" : Math.round(inUnit(lb) * 100) / 100);
  const number = (value) => { const input = box("input", value ?? "", "number"); input.inputMode = "decimal"; input.step = "any"; return input; };
  const [weight, sets, reps, empty] = [number(shown(on.next_lb)), number(on.next_sets), number(on.next_reps), number(shown(on.start_lb))];
  const machine = box("input", on.machine || "", "text");
  const form = el("form", "stacked thirds");
  form.append(
    field(say("Next time ({unit})", { unit: unit() }), weight), field(say("Sets"), sets), field(say("Reps"), reps),
    field(say("Machine"), machine, true), field(say("Empty ({unit})", { unit: unit() }), empty),
  );
  const row = el("div", "buttons");
  const reply = el("div", "reply");
  reply.setAttribute("aria-live", "polite");
  row.appendChild(button(say("Save"), "small"));
  if (on.next_lb != null || on.next_reps) row.appendChild(button(say("Clear next time"), "small", () => runTool("exercise_setup", { exercise: lift.name, clear: ["next"] }, reply, form)));
  form.append(row, reply);
  form.addEventListener("input", () => form.classList.add("editing"));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    // A box that was emptied clears what it had.
    const args = { exercise: lift.name, unit: unit(), clear: [], next_sets: Number(sets.value || 0), next_reps: Number(reps.value || 0), machine: machine.value.trim() };
    for (const [key, input] of [["next_weight", weight], ["start_weight", empty]]) input.value === "" ? args.clear.push(key) : (args[key] = Number(input.value));
    runTool("exercise_setup", args, reply, form);
  });
  node.appendChild(form);
}

// Push, pull, legs and shoulders, in the order the server gives: the biggest compound lift first.
function drawLifts() {
  if (writing("lifts")) return;
  const open = new Set([...document.querySelectorAll("#lifts details[open]")].map((node) => node.dataset.lift));
  const shortDay = (d) => dayLabel(d, { month: "short", day: "numeric" });
  $("gym-notes").replaceChildren(...data.gym.notes.map((note) => {
    const box = el("div", "gym-note");
    box.append(el("div", "day", say("Your note, {day}", { day: shortDay(note.date) })), el("p", "", note.text));
    return box;
  }));

  const drawLift = (lift) => {
    const card = el("div", "lift");
    const name = el("div", "name");
    const title = el("span", "", exerciseName(lift.name));
    name.appendChild(title);
    if (lift.best_dates?.includes(data.today)) title.append(" ", el("span", "badge", say("New best")));
    if (lift.status === "planned") name.appendChild(el("span", "tag", say("Planned")));
    else if (lift.estimated_max != null) name.appendChild(el("span", "", weightText(lift.estimated_max, 0)));
    card.appendChild(name);
    if (lift.goal) {
      const meter = el("div", "meter");
      const fill = el("span");
      fill.style.width = `${Math.min(100, ((lift.estimated_max || 0) / lift.goal) * 100)}%`;
      meter.appendChild(fill);
      const gap = lift.goal - (lift.estimated_max || 0);
      const goal = fmt(inUnit(lift.goal));
      card.append(meter, el("div", "detail", lift.estimated_max == null ? say("goal {goal}", { goal: weightText(lift.goal, 0) })
        : gap > 0 ? say("{gap} to your {goal} goal", { gap: weightText(gap, 0), goal }) : say("your {goal} goal is reached", { goal })));
    }
    const logged = lift.status === "logged";
    if (!logged) {
      card.appendChild(el("div", "detail", {
        goal: () => say("No sets logged yet"),
        planned: () => (lift.next_text ? say("No sets logged yet") : say("From your note, no sets logged yet")),
        "in words": () => say("Done on {day}, not saved as sets yet", { day: shortDay(lift.last_date) }),
        "warmed up": () => say("Only warm-ups so far"),
      }[lift.status]()));
    }
    // Last time, the best one, and what is next.
    const planned = lift.machine ? nextText(lift.machine) : "";
    if (logged || planned) {
      const row = el("div", "three");
      const cell = (label, ...lines) => {
        const node = el("div");
        node.append(el("div", "label", label), ...lines);
        row.appendChild(node);
      };
      if (logged) {
        cell(say("Last time, {day}", { day: shortDay(lift.last_date) }), ...lift.last_sets.map((run) => runLine(lift.name, run)));
        cell(say("Best, {day}", { day: shortDay(lift.best_date) }), el("div", "", setText(lift)));
      }
      cell(say("Next time"), planned ? el("div", "next", planned) : el("div", "none", "–"));
      card.appendChild(row);
    }
    const more = el("details", "more");
    more.append(el("summary", "", logged && lift.history.length > 1 ? say("Progress and next time") : say("Plan the next time")), el("div", "lift-more"));
    more.dataset.lift = lift.name;
    more.addEventListener("toggle", () => (more.open ? fillLift(more.lastChild, lift) : more.lastChild.replaceChildren()));
    more.open = open.has(lift.name);
    card.appendChild(more);
    return card;
  };

  const following = data.training.next ? data.training.next.groups : [];
  const groups = [["push", say("Push")], ["pull", say("Pull")], ["legs", say("Legs")], ["shoulders", say("Shoulders")], ["other", say("Other")]]
    .map(([day, title]) => [day, title, data.lifts.filter((lift) => lift.day === day)])
    .filter(([, , lifts]) => lifts.length);
  $("lifts").replaceChildren(...groups.map(([day, title, lifts]) => {
    const group = el("div", "gym-day");
    group.id = `gym-${day}`;
    const heading = el("h3");
    const label = el("div", "", title);
    if (following.includes(day)) label.appendChild(el("span", "tag", say("Next up")));
    heading.appendChild(label);
    const last = data.gym.last[day];
    if (last) heading.appendChild(el("span", "", say("Last on {day}, {ago}", { day: shortDay(last), ago: daysAgo(last) })));
    group.append(heading, ...lifts.map(drawLift));
    return group;
  }));
  if (!groups.length) $("lifts").textContent = say("No sets yet. Say: \"Bench, three sets of eight at 135.\"");
}

