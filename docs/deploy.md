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

An import only replaces what the last import wrote, so this can be run again later, without `--schema`.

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

In Claude on the web: claude.ai/customize/connectors, Add, Add custom connector. Give it a
name and the URL `https://<your worker>/mcp/<token>`, with "No sign in" for authentication. It is
listed under Plugins, and it then works in the phone app too, voice mode included (checked
2026-12-02). Choose "Allow always" the first time each tool asks, so voice doesn't stop for it.

Any other MCP client can use the same URL, or `/mcp` with `Authorization: Bearer <token>`.
A local client can run `python cli.py stdio` instead.

## 4. The dashboard

Open `https://calorie-tracker.<your-subdomain>.workers.dev/#token=<token>` once on each
device. The page keeps the token and drops it from the address bar. On a phone, "Add to
Home Screen" makes it an app.

## Another person

Someone else gets a database and a token of their own; the Worker and the dashboard are shared.

```sh
npx wrangler@4 d1 create calorie-tracker-2
python cli.py schema-sql --out data/schema-2.sql --unit kg --language tr --extras gym
```

Add the database to `wrangler.toml` with the binding `DB_2` (then `DB_3`, `DB_4`), and:

```sh
npx wrangler@4 d1 execute calorie-tracker-2 --remote --file data/schema-2.sql
npx wrangler@4 deploy
python -c "import secrets; print(secrets.token_urlsafe(32), end='')" > data/.token-2
npx wrangler@4 secret put MCP_TOKEN_2 < data/.token-2
python scripts/smoke.py https://calorie-tracker.<your-subdomain>.workers.dev --token <their token>
```

`--unit`, `--language` (`tr`, or leave it out for English) and `--extras` (`gym,sleep,friend`, some of
them, or `none`; leave it out for all) are what differs between people. They add the connector in
their own Claude account, where the free plan allows one custom connector, with their own link.
`cli.py backup` also copies the log of everyone with a `data/.token-<n>`. Whoever owns the Cloudflare
account can read every database in it, so tell them.

## The evening nudge (optional)

Every hour the Worker checks whether it is 9 pm where you are (the time zone setting, so it
follows you when travelling) and, if a [ntfy](https://ntfy.sh) topic is set, pushes the day's
total, any protein gap and the end-of-day message to your phone. It is off until you set one.
ntfy.sh topics are public to anyone who knows the name, so use a long random one:

```sh
python -c "import secrets; print('calories-' + secrets.token_hex(12))"
npx wrangler@4 secret put NTFY_TOPIC        # paste it
```

Subscribe to the same topic in the ntfy app. To see what tonight's push would say:
`GET /api/nudge` with the token. A different hour: the setting `nudge_hour` (0 to 23).

## Changing things later

- A new file in `migrations/`: on each person's database, and before the code.

  ```sh
  python cli.py backup
  npx wrangler@4 d1 migrations apply calorie-tracker --remote
  ```

  A database made with `schema-sql` has them already and says so. One from before the `migrations/`
  folder gets all of them.
- Code: `npx wrangler@4 deploy`.
- Before a push to a public repository: `python scripts/check_push.py` looks for databases, backups and your own
  tokens in every commit that would go out.
- A leaked link: make a new token and `secret put` it again; update the connector's URL.

## Backups

Put the Worker's address in `data/.url` (the token is already in `data/.token`), then:

```sh
python cli.py backup
```

It saves `data/backups/calories-<date>.db` and a line in `data/backups/backup.log`. To run it every
week on Windows, in PowerShell from the repository:

```powershell
$action = New-ScheduledTaskAction -Execute (Get-Command pythonw).Source -Argument 'cli.py backup' -WorkingDirectory $PWD
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 8pm
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable
Register-ScheduledTask -TaskName 'Calorie tracker backup' -Action $action -Trigger $trigger -Settings $settings
```

To look inside a copy: `python cli.py serve --db data/backups/calories-<date>.db`.

## Going back

The code, in a few seconds: `npx wrangler@4 rollback`. The databases can stay as they are, since a migration
only adds to them.

The data, to any minute of the last 7 days (30 on the paid plan), which also takes back everything logged
since:

```sh
npx wrangler@4 d1 time-travel restore calorie-tracker --timestamp=2026-03-05T18:00:00-05:00
```

Or to a backup, however old:

```sh
python cli.py restore-sql data/backups/calories-<date>.db        # writes data/restore.sql
npx wrangler@4 d1 execute calorie-tracker --remote --file data/restore.sql
```

Tables that are newer than the backup stay as they are.
