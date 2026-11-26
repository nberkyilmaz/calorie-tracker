# Deploying your own

Everything runs on Cloudflare's free plan. You need a Cloudflare account and Node (for
`npx wrangler`), and Python 3.11+ for the command line.

## 1. A database

```sh
npx wrangler@4 d1 create calorie-tracker
```

Put the `database_id` it prints into `wrangler.toml`. Then create the tables:

```sh
python cli.py schema-sql                       # writes data/schema.sql
npx wrangler@4 d1 execute calorie-tracker --remote --file data/schema.sql
```

If you have an exported log to start from, load it as well (this includes the schema):

```sh
python cli.py seed-sql data/calorie-log.md --schema
npx wrangler@4 d1 execute calorie-tracker --remote --file data/seed.sql
```

An import only replaces what the last import wrote, so this can be run again later.

## 2. Deploy, then set the token

```sh
npx wrangler@4 deploy
python -c "import secrets; print(secrets.token_urlsafe(32))" > data/.token
npx wrangler@4 secret put MCP_TOKEN < data/.token
```

Until the secret exists the Worker refuses everything but `/health`.

Check it end to end (reads only; `--write` also logs a test item and removes it):

```sh
python scripts/smoke.py https://calorie-tracker.<your-subdomain>.workers.dev
```

## 3. Connect the voice chat

In Claude on the web or desktop: Settings, Connectors, Add custom connector. Give it a
name and the URL `https://calorie-tracker.<your-subdomain>.workers.dev/mcp/<token>`. Leave
the OAuth fields empty. Connectors added there are available in the phone app too,
including voice mode, once switched on in the chat's tools menu.

Any other MCP client can use the same URL, or `/mcp` with `Authorization: Bearer <token>`.
A local client can run `python cli.py stdio` instead.

## 4. The dashboard

Open `https://calorie-tracker.<your-subdomain>.workers.dev/#token=<token>` once on each
device. The page keeps the token and drops it from the address bar. On a phone, "Add to
Home Screen" makes it an app.

## Changing things later

- Code: `npx wrangler@4 deploy`.
- A new table in `schema.sql`: `python cli.py schema-sql`, then `d1 execute` as above.
  Changing a column needs an `ALTER TABLE` by hand.
- A leaked link: make a new token and `secret put` it again; update the connector's URL.
