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
- The interface is available in English, German, French, Italian, Spanish and Serbian (Cyrillic and Latin), with light and dark themes. Logged-in users pick their language and theme under **Preferences** (⚙ next to their name). The default is English, and the theme follows the device.
- Each quiz has a language, set in the editor. If WikiQuiz is translated into that language, players and the projector screen see everything in it. Otherwise they see English.

## Running a quiz

1. Click **Host** on a quiz, then **Open lobby**. The screen shows a QR code, the join link (`/j/<code>`) and the code itself. Each quiz keeps the same link for every game.
2. Players scan the code or open the link, enter a name and wait. They can also join after the quiz has started.
3. Click **Start quiz**, then keep pressing the main button (or Space / → / a presentation clicker). The quiz goes through:
   - an intro for each section
   - each question with its countdown; it closes when time runs out, when every online player has answered, or when you click **End answering** (the arrow keys and clickers do nothing while players are answering, so the answer reveal can't be skipped by accident)
   - the answer reveal with how many players chose each answer
   - the top scorers after each section
   - the final podium
4. A correct answer earns between 100% (instant) and 50% (at the buzzer) of the question's points (1000 by default). Ties are broken by total time spent on correct answers.
5. Results of past games are listed on the quiz's Host page.
6. The host screen plays quiet background music, turned down while a question is on screen. The **♪ Music** button and slider in the bottom bar turn it off or change the volume, and the setting is remembered in the browser. Browsers block sound until the page is clicked, so the music starts on your first click. The tracks are by Kevin MacLeod (CC BY 3.0) and stream from Wikimedia Commons, and the playing track is credited on screen. Change the list in `wikiquiz/static/js/music.js`.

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

## Translations

Messages are written in English in the code: `_()` / `_n()` in Python and templates, `t()` / `tn()` in `static/js`. The translations live in `wikiquiz/translations/<lang>.json`, which map the English text to the translation. For plurals, the value is a list of the language's plural forms. Serbian Latin is transliterated automatically from `sr.json`. `tests/test_i18n.py` fails if any message is missing from a catalog or no longer used, or if a translation's `{placeholders}` don't match. To add a language, add it to `LANGUAGES` in `wikiquiz/i18n.py` (plus a plural rule if needed) and add its JSON file.

## Architecture

- **Flask** with SQLAlchemy and Alembic migrations (Flask-Migrate). Pages are Jinja templates with small vanilla JS.
- **Flask-SocketIO** (threading mode, `simple-websocket`) for the live game. It uses WebSocket when available and falls back to long-polling. Production runs **one gunicorn worker with many threads**, so all sockets of a game share one process.
- **Database:** ToolsDB (MariaDB) on Toolforge, SQLite locally and in tests.
- All JS and CSS is self-hosted (`wikiquiz/static/vendor/`), as Toolforge's privacy policy requires.

## Deployment

See [docs/deployment-toolforge.md](docs/deployment-toolforge.md).

## License

MIT
