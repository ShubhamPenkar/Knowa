# Knowa

Knowa tells a business owner why customers leave, who to contact, and whether contacting them worked. You need a list of past customers, not a data scientist.

Most churn tools stop at a risk score. A score can't say whether a discount or a phone call changes anything, because most contacted customers would have stayed anyway. Knowa leaves a random group of customers alone (the holdout) and compares the two groups. What it recommends next depends on that comparison.

## How it works

1. **Upload past customers,** including who left. Knowa asks one question, then shows which groups left most. The home page always ends with one next step.
2. **Upload today's customers.** Knowa estimates each one's risk, weighs their value against the cost of each action, and ranks who to contact. It sets a random holdout aside.
3. **Contact the list.** Assign follow-ups to teammates. Knowa warns before anyone contacts a holdout customer.
4. **Record what happened** to everyone, including the holdout, with one Excel or CSV file.
5. **Read the result.** You see the effect of contact with its uncertainty, for the whole campaign and per action. The verdict is "working", "making it worse", "no clear effect" or "too early to tell".
6. **Repeat.** The next list uses the measured effects. A retrained model replaces the current one only if it predicts better on customers neither has seen.

Open any customer to see their warning signs, what to do and your notes. The technical pages are under "More tools": they show how the model scored a customer (SHAP, cross-checked with LIME) and let you try what-if changes. A what-if shows what the model learned, not what would happen if you made the change.

## Quick start

You need Python 3.11+ and Node 18+. On macOS, run `brew install libomp` if XGBoost reports an OpenMP error.

```bash
cd backend
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
python scripts/seed_data.py --with-project
uvicorn app.main:app --reload
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in as `demo@example.com` with the password `demo-password`. The sample project already has a model and a customer list. On the "Who to contact" page, choose "Record what happened" and upload `backend/data/samples/outcomes.csv` to see a measured result. The sample customers are made up.

To see what a new owner sees, sign up instead and choose "Try it with sample data".

`docker compose up --build` starts the same thing plus Redis and the background workers.

## Start with a problem

An owner types their problem, such as "Members keep cancelling and I don't know why", and adds a file. Knowa works out which kind of problem it is and which column records it, shows that back, and starts only when the owner agrees.

It covers things that did or didn't happen to each customer: leaving, not buying again, not paying back, paying late, returning products, missing appointments, complaining, buying and upgrading. Any other yes-or-no column works too, with plainer wording. For questions about trends, forecasts, amounts or prices, it says it can't answer yet and suggests what it can do. Contact lists cover only things the owner wants less of.

This works without AI help, using keywords. With AI help on, it also understands problems worded in unusual ways.

## Every week, without uploads

On **Who to contact**, link the Google Sheet (or online CSV or Excel file) where you already keep your customers. Every week Knowa reads it again and:

- records who left, from the same column you set up with, and counts customers who are still there once their check-back time has passed as having stayed
- makes a fresh list from everyone who hasn't left
- puts a **This week** summary at the top of Home: who to start with, overdue follow-ups, whether contacting people is working and, if you say what a customer is worth, what that saved in money
- emails owners and admins the same summary, once email is set up

Knowa only reads the sheet. Links must be public `https` addresses; Knowa won't open private or internal addresses. The refresh runs from the Celery beat schedule, or the first time someone opens Home once the sheet is a week old.

## What it remembers

A one-off analysis sees a customer once. Knowa keeps every list, so Home can also say:

- **Who is getting worse.** Customers whose risk rose by 10 points or more since the last list, and what is different, such as "Visits: was 9, now 2". Details that move for everyone, like months as a customer, are ignored. Customers left alone for comparison are not named. Nothing is shown right after retraining, because scores from two models can't be compared.
- **Whether its warnings came true.** Once a list's check-back time has passed and most results are in, it compares the riskiest fifth of the customers nobody contacted with the rest, and says so when it was wrong.

Paying late, returning products, missing appointments and complaining can happen again, so customers who did it before stay on the list, marked "Paid late before". A linked sheet only counts a new case for customers who had none when the list was made. Record repeats by hand.

## AI help

Knowa can write a first draft of what to say to a customer (an email, a text or call notes) and answer questions such as "Why do monthly members leave?". It uses Claude (from Anthropic) or Gemini (from Google), whichever you choose, with these limits:

- It only puts numbers Knowa has calculated into words. It never calculates, ranks or predicts.
- For a question, it can ask Knowa to look things up, such as comparing plans among newer customers, for up to 6 rounds. Lookups are read-only. Gaps that could be luck are reported as "no clear difference", without the figures.
- An answer containing a number Knowa didn't supply is sent back once, then not shown. This catches invented numbers, not a real number used wrongly.
- It only suggests. Nothing is sent to a customer or changed anywhere until the owner does it.
- When an owner types a problem, it only picks from Knowa's list of problems and the columns in the file. The owner confirms before anything runs.
- It receives the owner's typed question or problem, warning signs, group counts and results. For a new file it also receives column names, and the answers in columns with 10 or fewer (such as Yes and No). Columns that look personal and answers given by fewer than 5 customers are held back. It never receives customer rows, names, emails, phone numbers or customer IDs. Drafts say [first name] where the name goes.

Without credentials, the rest of Knowa works the same and the AI buttons are hidden or explain that AI help is off.

- **Claude** (the default) is paid. On your own computer, run `ant auth login` (or set `ANTHROPIC_API_KEY`) before starting the backend.
- **Gemini:** set `ASSISTANT_PROVIDER=gemini` and `GEMINI_API_KEY`. Google may use what is sent on its free tier to improve its products, and people may read it, so use the free tier with sample data only. For a real business, use a paid key.

## What the numbers mean

- **Risk** is calibrated: of customers scored 30%, about 30% should have the outcome. The project page shows how far off it was on records the model never saw.
- **Useful or not.** A model that barely beats quoting the average rate is labelled as not worth spending on.
- **Effect** is the holdout's bad-outcome rate minus the contacted group's, with a 95% Newcombe interval. Customers count in the group they were assigned to, whether or not anyone reached them.
- **Until an action is measured,** its effect is an assumption from the catalog and is labelled that way.

Small campaigns often end in "too early to tell". The Results page says how many customers you need. For a typical campaign that is several thousand. [The ranking study](docs/ranking-study.md) shows what this buys you and when it doesn't help.

## Data and fairness

- Names, emails, phone numbers and addresses are never used to predict anything and never sent to the AI. Choose a name column to see who is who on your lists. Names are stored with the list, and appear on your team's screens, in downloads and in the weekly email.
- Sensitive columns such as age and gender are left out of training unless you turn them on. The model is still checked for uneven results between those groups.
- Choose a date column to test the model on your newest records. This is more realistic than a random split.
- A column that gives the answer away (recorded after the outcome, for example) will make any model look good. Check your columns before trusting a high score.

## Running it for real

Read [the pilot guide](docs/pilot-guide.md) before using results to spend money. To deploy:

1. Set `ENVIRONMENT=production` and `DEBUG=false`.
2. Set `JWT_SECRET` to a long random value. The app refuses to start outside development without one.
3. Set `DATABASE_URL` to a Postgres database, then run `alembic upgrade head` in `backend/`. If the database was created by an older version of Knowa, run `alembic stamp 0001` first.
4. Set the allowed web address, for example `CORS_ORIGINS=["https://app.example.com"]`. Build the frontend with `npm run build`, and serve `frontend/dist` behind HTTPS with `/api` passed to the backend.
5. Keep `DATA_PATH` and `MODEL_PATH` on storage that is backed up. Only load model files that Knowa wrote, because loading a model file can run code.
6. For password reset emails, set `PUBLIC_URL`, `SMTP_HOST`, `SMTP_FROM` and your mail login (see `.env.example`). Without them, owners and admins make reset links in Settings. An owner who is locked out can run `python scripts/reset_link.py their@email` on the server.
7. Behind a proxy, start uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy address>`. Otherwise sign-in limits treat everyone as one caller.
8. For AI help, set `ANTHROPIC_API_KEY`, or `ASSISTANT_PROVIDER=gemini` with a paid `GEMINI_API_KEY`. Set `ASSISTANT_ENABLED=false` to turn it off. Each workspace gets `ASSISTANT_DAILY_LIMIT` drafts and questions a day (50 by default). One question can take up to 6 paid requests.
9. Run the Celery worker and beat if you want nightly follow-up reminders, weekly sheet refreshes and briefings without anyone opening Knowa, and, with `AUTO_RETRAIN=true`, nightly retraining.

`docker-compose.yml` is for development only.

Every setting and its default is in [backend/app/config.py](backend/app/config.py).

## Development

```bash
cd backend
PYTHONPATH=. pytest tests -q
python scripts/ranking_study.py

cd ../frontend
npm run build
```

If you change `app/db/models.py`, add a migration with `alembic revision --autogenerate`. CI fails if you forget.

| Where | What |
|---|---|
| `backend/app/routes/queue.py` | Customer lists, outcomes, results, costs, retraining |
| `backend/app/services/queue_service.py` | Ranking customers and drawing the holdout |
| `backend/app/ml/lift.py` | Measuring effects |
| `backend/app/services/project/` | Projects, training, scoring, what-if, retraining |
| `backend/app/recommendations/` | Action catalog and assumed effects |
| `backend/app/ml/` | Models, calibration, explanations, data profiling |
| `frontend/src/pages/` | One file per screen |

The API documents itself at http://localhost:8000/docs. Other systems can call it with an API key, which you create with `POST /api/auth/api-keys`.

The data profiling and cross-dataset analysis pages still work but aren't being extended. They don't feed the customer list.

## Limits

- Knowa has been tested on simulated customers. It has not been through a real pilot yet.
- Customers and outcomes arrive as Excel or CSV files, or a linked Google Sheet. From a workbook, Knowa reads the visible sheet with the most rows. Old .xls files and workbooks with a password need saving as .xlsx first. There is no direct CRM or billing integration yet.
- One file is enough. Customers Knowa learned from are scored by versions of the model that never saw them, put on the same scale as everyone else. Models trained before this change need training again to get those scores.
- It ranks by risk, value and average effect per action. It does not yet learn which kinds of customer respond best.

## License

[MIT](LICENSE)
