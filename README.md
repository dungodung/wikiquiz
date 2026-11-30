# WikiQuiz

A free, open-source live quiz platform for Wikimedians, running on
[Toolforge](https://wikitech.wikimedia.org/wiki/Help:Toolforge).

- Quizmasters log in with their Wikimedia account (OAuth 2.0, **identity only**: WikiQuiz never edits any wiki).
- Every quiz has a permanent, shareable join link and QR code. Players join from any device, pick a name, and answer. They don't need an account.
- The quizmaster starts the quiz, moves through it, and ends it. The top scorers are shown after each section.
- Quizzes are organised into sections. Sections and questions can be illustrated with Wikimedia Commons images, with attribution shown.
- Questions are multiple choice with one correct answer. Points are higher for faster answers, and the data model leaves room for more question types.
- Quizzes can be built in the editor or imported from a Google Doc.
- A quiz can be shared with other registered WikiQuiz users, who can then edit and host it.

## Local development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # optional; DEV_LOGIN=1 lets you log in without OAuth
make dev                        # migrates the SQLite DB and serves on http://127.0.0.1:5000
make test
```

`DEV_LOGIN=1` replaces OAuth with a "log in as any username" form. It is refused
when the app detects Toolforge.

To use real OAuth locally, register an OAuth 2.0 consumer
(see [docs/deployment-toolforge.md](docs/deployment-toolforge.md)) with the callback
`http://localhost:5000/oauth/callback`, then set `WIKIQUIZ_OAUTH_CLIENT_ID`,
`WIKIQUIZ_OAUTH_CLIENT_SECRET`, and `WIKIQUIZ_OAUTH_REDIRECT_URI`.

## Architecture

- **Flask** with SQLAlchemy and Alembic migrations (Flask-Migrate). Pages are Jinja templates with small vanilla JS.
- **Flask-SocketIO** (threading mode, `simple-websocket`) for the live game. It uses WebSocket when available and falls back to long-polling. Production runs **one gunicorn worker with many threads**, so all sockets of a game share one process.
- **Database:** ToolsDB (MariaDB) on Toolforge, SQLite locally and in tests.
- All JS and CSS is self-hosted (`wikiquiz/static/vendor/`), as Toolforge's privacy policy requires.

## Deployment

See [docs/deployment-toolforge.md](docs/deployment-toolforge.md).

## License

MIT
