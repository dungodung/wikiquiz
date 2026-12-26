# WikiQuiz

A free, open-source live quiz platform for Wikimedians, running on
[Toolforge](https://wikitech.wikimedia.org/wiki/Help:Toolforge).

- Quizmasters log in with their Wikimedia account (OAuth 2.0, **identity only**: WikiQuiz never edits any wiki).
- Every quiz has a permanent, shareable join link and QR code. Players join from any device, pick a name, and answer. They don't need an account.
- The quizmaster starts the quiz, moves through it, and ends it. The top scorers are shown after each section.
- Instead of hosting, a quiz or poll can be shared as a **self-paced link** (**Play at your own pace** on the host page), open for 1–30 days or until closed. People answer whenever they like, each with their own timer kept on the server, see the answer after each question, and the leaderboard builds up over time. The quizmaster's page shows everyone's progress; players can come back after it closes to see the final results.
- Quizzes can be played in **teams**: when opening the lobby, tick **Play in teams** and list 2–8 team names. Players either pick their team when joining (and can switch until the quiz starts) or are assigned to keep teams even. A team's score is its players' average (fair for uneven teams) or their total. Team standings are shown with the leaderboards and on the results page.
- Quizzes are organised into sections. Sections and questions can be illustrated with Wikimedia Commons images, with attribution shown.
- When creating, choose a **quiz** (scored, with a leaderboard) or a **poll** (anonymous, no points, results live on the screen, like Mentimeter). See [Question types](#question-types).
- Quizzes and polls can be built in the editor or imported from a Google Doc, with every question type. The format is explained in the app at `/quiz/import/help`.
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

## Question types

**Quiz questions** (scored; faster answers earn more):

| Type | Players… | Scoring |
|---|---|---|
| Single choice | pick one answer | the one correct answer |
| Multiple select | pick every answer they think is right | only the exact set of correct answers |
| True or false | pick one of two | like single choice |
| Type the answer | type a short answer | matches any accepted answer, ignoring case, accents and punctuation |
| Put in order | drag shuffled items into order | shared out by how many items are in the right place |
| Guess the number | enter a number | full points within the tolerance, fewer up to three times as far |
| Find on the map | tap a world map | full points within the radius, fewer up to three times as far |

**Poll questions** (no points; the screen shows the answers live as they come in). They can be used in polls and, unscored, in quizzes:

| Type | Participants… | The screen shows |
|---|---|---|
| Multiple choice | pick one answer (or several, if allowed) | a count per answer |
| Yes or no | pick one of two | a count per answer |
| Word cloud | send words, one at a time (limit per person optional) | a word cloud; frequent words are bigger |
| Open answers | write longer answers, one at a time (limit per person optional) | a wall of answer cards, newest first |
| Scale | choose a value on a slider (with end labels) | a histogram with average and median |
| Ranking | drag items into their own order | the average ranking |
| Pins on a map | tap a world map | every pin on the map |
| Number | enter a number (with an optional unit) | a histogram with average, median and range |

The quizmaster can hide a word or an answer card from the screen (hover over it and click ×), for example if it is rude. Removing a player also removes their answers from the results.

Polls skip section intros and leaderboards, have no time limit by default (0 = no limit, the quizmaster closes voting), don't close by themselves when everyone has answered, and participants join without a name. The results page lists the answers to every question. The world map is a simplified copy of [BlankMap-Equirectangular.svg](https://commons.wikimedia.org/wiki/File:BlankMap-Equirectangular.svg) (CC0).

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
