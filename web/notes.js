// The Notes tab: every note there is, with a way to write, change and delete one.
"use strict";

const NOTE_KINDS = () => [["body", say("Body")], ["training", say("Training")], ["general", say("General")], ["app", say("App")], ["old", say("Old log")]];
let notesShown = ""; // the kind that is picked, or all of them

function drawNotes() {
  if (writing("notes")) return;
  const kinds = NOTE_KINDS().filter(([kind]) => data.notes.some((note) => note.kind === kind));
  if (!kinds.some(([kind]) => kind === notesShown)) notesShown = "";
  $("note-kinds").replaceChildren(...[["", say("All")], ...kinds].map(([kind, label]) => {
    const count = data.notes.filter((note) => !kind || note.kind === kind).length;
    const chip = button(`${label} ${count}`, "chip", () => { notesShown = kind; drawNotes(); });
    chip.setAttribute("aria-pressed", String(kind === notesShown));
    return chip;
  }));
  const found = data.notes.filter((note) => !notesShown || note.kind === notesShown);
  $("notes").replaceChildren(...found.map(noteItem));
  if (!found.length) $("notes").append(el("li", "", say("No notes yet.")));
}

function noteItem(note) {
  const item = el("li");
  const label = NOTE_KINDS().find(([kind]) => kind === note.kind)[1];
  const head = el("div", "head");
  const what = el("div", "what");
  what.append(el("span", "tag", label), el("span", "when", note.date ? dayLabel(note.date) : ""));
  const buttons = el("div", "buttons");
  // A second tap deletes: there is no undo on the page.
  const remove = button(say("Delete"), "small", () => {
    if (remove.dataset.sure) {
      runTool("remove_entry", { entry_id: note.id }, $("notes-reply"));
      return;
    }
    remove.dataset.sure = "1";
    remove.textContent = say("Delete it?");
    setTimeout(() => { delete remove.dataset.sure; remove.textContent = say("Delete"); }, 4000);
  });
  buttons.append(button(say("Edit"), "small", () => item.replaceChildren(noteForm(note))), remove);
  head.append(what, buttons);
  const words = el("p", "words", note.text);
  item.append(head, words);
  if (note.text.length > 260) {
    words.classList.add("cut");
    const more = button(say("Show all of it"), "link", () => {
      const cut = words.classList.toggle("cut");
      more.textContent = cut ? say("Show all of it") : say("Show less");
    });
    item.appendChild(more);
  }
  return item;
}

function noteForm(note) {
  const form = el("form", "editing stacked");
  const words = box("textarea", note.text);
  words.rows = Math.min(16, Math.max(3, Math.ceil(note.text.length / 45) + (note.text.match(/\n/g) || []).length));
  form.appendChild(field(say("Note"), words, true));
  const kind = choice(NOTE_KINDS().filter(([key]) => key !== "old"), note.kind);
  const day = box("input", note.date, "date");
  if (note.date) form.append(field(say("Kind"), kind), field(say("Date"), day));
  const row = el("div", "buttons");
  row.append(button(say("Save"), "primary"), button(say("Cancel"), "", () => { form.classList.remove("editing"); drawNotes(); }));
  form.appendChild(row);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const args = { entry_id: note.id, text: words.value.trim() };
    if (note.date) Object.assign(args, { about: kind.value, date: day.value || note.date });
    if (args.text) runTool("fix_entry", args, $("notes-reply"), form);
  });
  return form;
}

$("note-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const words = $("note-text");
  if (!words.value.trim()) return;
  if (await runTool("log_event", { text: words.value.trim(), about: $("note-kind").value }, $("notes-reply"))) words.value = "";
});
