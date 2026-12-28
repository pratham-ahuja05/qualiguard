# Deployment

**Status: live since 28 December 2026.**

| Part | Address |
|---|---|
| Website | <https://qualiguard-agent.vercel.app> |
| API | `https://qualiguard-api.onrender.com` |
| MCP service | `https://qualiguard-mcp.onrender.com/mcp`, refuses calls without a run token |

The steps below are how it was set up. The results of the live checks are near the end.

Plan facts were read from the providers' documentation on 26 December 2026. Check them again in your
own dashboards, because free plans change. None of these steps needs a payment card. If a provider
asks for one, stop.

| Part | Host | Project root | Build | Start | Health path |
|---|---|---|---|---|---|
| Website | Vercel, Hobby | `frontend` | `npm run build`, output `dist` | Static files | None |
| `qualiguard-api` | Render, Free, Docker | `backend` (Dockerfile) | Docker | Image default | `/api/health/live` |
| `qualiguard-mcp` | Render, Free, Docker | `backend` (Dockerfile) | Docker | See `dockerCommand` in [render.yaml](../render.yaml) | `/health/live` |
| Database | Neon, Free | None | None | None | None |

The health paths are `/live`, not `/ready`. Render calls them every few seconds, and `/ready` queries
the database, so Neon could never sleep and would use up its free hours.

## 1. Create the secrets

Run this five times, and keep the values in a password manager:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

You need: `APP_DB_PASSWORD`, `MCP_DB_PASSWORD`, `DEMO_PASSWORD`, `MCP_SIGNING_KEY`, and a spare. Do not
reuse local values: production refuses anything that starts with `local-only-`.

## 2. Create the database (Neon)

1. Create a free project named `qualiguard`: PostgreSQL 17 or 18, region AWS Singapore. The live
   project uses 18, and all tests pass on both.
2. Copy the connection string with **connection pooling turned off**. Everything here uses the direct
   address, because the two services open few connections.
3. In the repository root, create `.env.hosted`. Git ignores it, and Docker builds never copy it.
   Do not put quotes around the values.

```ini
OWNER_DATABASE_URL=postgresql://<owner>:<password>@<host>/<database>?sslmode=require
APP_DB_PASSWORD=<generated>
MCP_DB_PASSWORD=<generated>
DEMO_USERNAME=demo
DEMO_PASSWORD=<generated>
APP_DATABASE_URL=postgresql://qg_app:<APP_DB_PASSWORD>@<host>/<database>?sslmode=require
MCP_DATABASE_URL=postgresql://qg_mcp:<MCP_DB_PASSWORD>@<host>/<database>?sslmode=require
```

## 3. Create the tables, roles and grants

Migrations run only from your machine. The hosted services never hold the owner password.

```powershell
docker build --target migrate -t qualiguard-migrate backend
docker run --rm --env-file .env.hosted qualiguard-migrate
```

Expected: `Database is migrated and ready.` It is safe to run again. It creates `qg_app` and
`qg_mcp`, applies every migration with its grants, and sets the demo password.

Check that the MCP role cannot change a record:

```powershell
'UPDATE quality_records SET version = version;' | docker run --rm -i --env-file .env.hosted postgres:17 sh -c 'psql $MCP_DATABASE_URL'
```

Expected: `ERROR:  permission denied for table quality_records`. If it prints `UPDATE`, stop.

## 4. Create the two services (Render)

1. Push the code to GitHub, including `render.yaml`.
2. In Render choose **New > Blueprint** and select the repository. It should show two **Free** web
   services. If it shows a price, stop.
3. Fill in the values it asks for:

| Variable | `qualiguard-api` | `qualiguard-mcp` |
|---|---|---|
| `DATABASE_URL` | `APP_DATABASE_URL` from `.env.hosted` | `MCP_DATABASE_URL` from `.env.hosted` |
| `MCP_SIGNING_KEY` | Generated value | The same value |
| `ALLOWED_HOSTS` | `<api name>.onrender.com` | `<mcp name>.onrender.com` |
| `MCP_URL` | `https://<mcp name>.onrender.com/mcp` | |
| `ALLOWED_ORIGINS` | `https://<project>.vercel.app` | |
| `TRUSTED_PROXY_HOPS` | `0` for now, see step 6 | |
| `GEMINI_API_KEY` | Your key | |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite`, the only model tested live | |
| `VISITOR_DAILY_RUNS`, `GLOBAL_DAILY_RUNS`, `GLOBAL_DAILY_MODEL_CALLS` | See "Quotas" | |

`render.yaml` already sets `ENVIRONMENT`, `PORT`, `BUSINESS_TIMEZONE` and `MODEL_PROVIDER`.

4. Render may add letters to a name that is taken. If so, correct `ALLOWED_HOSTS` and `MCP_URL`, then
   choose **Manual Deploy**.
5. Open `https://<api name>.onrender.com/api/health/ready`. It should answer `{"status":"ready"}`.

## 5. Create the website (Vercel)

1. In [frontend/vercel.json](../frontend/vercel.json), check that the address is the API's real Render
   name. Commit and push. This address is not a secret.
2. In Vercel choose **Add New > Project** and select the repository. Set **Root Directory** to
   `frontend`. The framework, build command and output folder come from `vercel.json`.
3. Add no environment variables. The website needs none, and a key placed here could become public.
4. If the address differs from `ALLOWED_ORIGINS` on the API, correct it there and redeploy the API.

## 6. Count the proxies

Login limits need the visitor's address, which arrives through several proxies.

1. Sign in once on the website.
2. In the API's Render logs, find `Login request passed through N forwarded address entries`.
3. Set `TRUSTED_PROXY_HOPS` to that number and redeploy the API.

Until then the limit still works, but all visitors share it. On the live site the number is 4.

## Quotas

| Provider | Free limit | When it is used up |
|---|---|---|
| Render | 750 instance hours a month, shared by all your free services | They stop until next month |
| Neon | 100 compute hours a month and 1 GB per project | The database stops |
| Vercel | Hobby usage limits | Features pause, for up to 30 days |
| Gemini | Different for each account and model, shown in Google AI Studio | The app explains it and suggests trying later |

Two Render services that never slept would need about 1,460 hours a month, twice the allowance. So do
not add a monitor that keeps them awake.

Set the three run limits from **your** Gemini quota. The one measured investigation used 7 model
calls. Divide your daily requests by about 10 for `GLOBAL_DAILY_RUNS`, and set
`GLOBAL_DAILY_MODEL_CALLS` a little below your daily requests.

## Later changes and rollback

| Task | How |
|---|---|
| Release with a new migration | Run step 3 first, then deploy the API and MCP, then the website. Migrations so far only add things, so the old code keeps working |
| Roll back the code | Render: the service's **Deploys** page, choose an earlier deploy, then **Rollback**. Vercel: **Deployments**, then **Instant Rollback** |
| Roll back the last migration | Roll back the code first, then run `docker run --rm --env-file .env.hosted qualiguard-migrate python -m qualiguard.ops.bootstrap downgrade 0002`. **This deletes saved Lab results** |
| Change the demo password | Edit `DEMO_PASSWORD` in `.env.hosted` (12 characters or more) and run step 3 |
| Change a database password | Edit `.env.hosted`, run step 3, then update `DATABASE_URL` on that service |
| Change the signing key | Update both services. Investigations in progress will fail |

## Checks after deployment

Done on 28 December 2026. "Script" means requests sent to the live site. "Author" means checked by hand
in a browser.

| Check | Result | By |
|---|---|---|
| Website opens over HTTPS with its security headers | Passed | Script |
| Wrong password is refused, and the demo login works | Passed | Script |
| Cookies are Secure, and logout ends access | Passed | Script |
| 45 records are created, and the model is live Gemini | Passed | Script |
| All four Lab experiments | Passed | Script |
| MCP refuses calls with no token or a wrong one (401) | Passed | Script |
| API docs and test fixtures are not found | Passed | Script |
| Requests from another website are refused (403) | Passed | Script |
| `qg_mcp` cannot change a record or read users in Neon | Passed | Script |
| Assignment question with live Gemini, steps shown live | Passed | Author |
| Approve, reject and Audit | Passed | Author |
| A waiting proposal survives an API restart | Passed | Author |
| After 20 quiet minutes, "Starting the server…" and then the page | **Not checked yet** | |

## Risks until the review

- **Sleeping.** The first visit after 15 quiet minutes takes about a minute, and the first question
  may wait again for MCP. The website explains this and continues by itself.
- **Quotas.** If a monthly limit is used up, the demo is offline until it resets. Check the dashboards
  every few days, and have no other free Render services running in the same workspace.
- **Restarts.** Render may restart free services at any time. An investigation in progress is then
  marked interrupted. Saved proposals and decisions are not affected.
- **Streaming.** Live steps work through Vercel's proxy today. If that changes, the page fetches the
  same steps itself after a few quiet seconds.
- **Shared AI limit.** All visitors together get 15 questions a day, and each browser gets 5.
- **Direct calls.** Someone who calls the Render address directly can fake their address and avoid the
  per-visitor login limit. The overall login limit still applies.
