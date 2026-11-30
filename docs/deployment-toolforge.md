# Deploying WikiQuiz to Toolforge

WikiQuiz runs on the Toolforge **build service** (buildpacks). The `Procfile` defines:

- `web`: gunicorn with **1 worker and 64 threads**. Socket.IO keeps per-connection state in process memory, so it needs exactly one worker.
- `migrate`: `flask db upgrade`, run as a one-off job after each deploy.

## 1. Register an OAuth 2.0 consumer

At <https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2>:

- **Application name:** WikiQuiz
- **OAuth "callback" URL:** `https://wikiquiz.toolforge.org/oauth/callback`
- **Client is confidential:** yes
- **Types of grants:** *User identity verification only, no ability to read pages or act on a user's behalf.*
- Leave "Request authorization for specific permissions" unticked. Email access is not needed.

Keep the client ID and secret.

## 2. Create the database (once)

```bash
ssh login.toolforge.org
become wikiquiz
sql tools
MariaDB> CREATE DATABASE IF NOT EXISTS `<TOOL_TOOLSDB_USER>__wikiquiz`
         CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

The app reads the database user and password from the `TOOL_TOOLSDB_USER` / `TOOL_TOOLSDB_PASSWORD` envvars, which Toolforge provides. It connects to `tools.db.svc.wikimedia.cloud` and the database `<user>__wikiquiz`. `DB_NAME` and `DB_HOST` override the defaults.

## 3. Secrets and settings

```bash
toolforge envvars create SECRET_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
toolforge envvars create WIKIQUIZ_OAUTH_CLIENT_ID <client id>
toolforge envvars create WIKIQUIZ_OAUTH_CLIENT_SECRET <client secret>
toolforge envvars create WIKIQUIZ_OAUTH_REDIRECT_URI https://wikiquiz.toolforge.org/oauth/callback
# Optional: only if Socket.IO's same-origin check fails behind the proxy.
toolforge envvars create WIKIQUIZ_ALLOWED_ORIGINS https://wikiquiz.toolforge.org
```

## 4. Build, migrate, run

```bash
toolforge build start https://github.com/dungodung/wikiquiz
toolforge jobs run migrate --image tool-wikiquiz/tool-wikiquiz:latest --command migrate --wait
toolforge webservice buildservice start --mount=none
# later deploys:
toolforge build start https://github.com/dungodung/wikiquiz && \
  toolforge jobs run migrate --image tool-wikiquiz/tool-wikiquiz:latest --command migrate --wait && \
  toolforge webservice restart
```

Note: `toolforge jobs run` fails if a job named `migrate` still exists from the previous run. Delete it first with `toolforge jobs delete migrate`.

## 5. Check it

- `https://wikiquiz.toolforge.org/healthz` returns `{"ok": true}`.
- Open a game's host screen. In the browser devtools Network tab, the Socket.IO connection should upgrade to `websocket`. Long-polling also works if it doesn't.
- Logs: `toolforge webservice logs -f`.
