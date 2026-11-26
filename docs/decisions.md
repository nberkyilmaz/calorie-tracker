# Decisions

**D1. The voice chat stays the way food comes in.** Typing into an app is what made
tracking stop before; talking didn't. The project gives the chat somewhere permanent to
write instead of replacing it. The dashboard is for looking back, with a text box for when
talking isn't possible.

**D2. An MCP connector, not an app.** The chat already understands "half a 572 g wrap with
sauce"; what it lacked was memory, the owner's labels, and arithmetic it can be trusted
with. A connector adds exactly those, and works from any MCP client.

**D3. The server does the arithmetic, the model does the language.** The model turns speech
into items and estimates what has no label. The server does label maths, rounding,
running totals, weekly limits and trends, so the numbers don't drift with the model.

**D4. A number under its label gives way to the label.** The log's rule is "be
conservative: round up". If the model says 150 for 50 g of cheddar and the label says 200,
200 is logged and the answer says so.

**D5. Two numbers per entry.** What was logged (rounded up) and the likely figure. The total
uses the first, the maintenance estimate the second, and the gap shows what the round-up
rule costs.

**D6. One Python codebase for the laptop and the Worker.** A `Store` with three methods
hides SQLite versus D1. The project has no Python packages at all, which also keeps the
Worker on plain `wrangler deploy`.

**D7. Cloudflare Workers and D1, free plan.** Always on, no cold-start sleep to wait through
in a voice conversation, no server to keep patched, and the account already runs another
project's Worker. A VPS was ruled out because the one available runs other jobs that must
not be disturbed.

**D8. MCP written from the spec, stateless.** Streamable HTTP allows a server to answer each
POST with plain JSON and keep no session. That fits a Worker, needs no SDK, and is small
enough (`mcp.py`) to read in one sitting.

**D9. A token in the path, for now.** Voice clients add a connector by URL. A 256-bit token
in the path (or a Bearer header) is the simplest thing that keeps the log private; it is
compared in constant time and can be replaced with one `wrangler secret put`. OAuth is the
upgrade if the connector is ever shared.

**D10. Health data never goes in git.** Not in a private repo either: a repo can be made
public later and its history goes with it. Tests run on a made-up log.

**D11. Notes explain the weight chart.** Starting creatine, the first gym day and salty
meals move the scale for days. They are kept as events and drawn on the chart so a jump
reads as water, not failure. Progress is judged by the weekly average.

**D12. Answers are written to be heard.** One or two sentences, numbers rounded, the
running total last. Long notes are cut to their first clause.
