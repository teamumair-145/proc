# SecureExam Proctor

A simple online exam system with browser-based anti-cheating checks —
no camera/webcam involved, no permissions requested.

## What it detects (flags)

| Violation                | How it's detected                                                |
|--------------------------|--------------------------------------------------------------------|
| Tab switch / minimize     | Browser's built-in **Page Visibility API** (`visibilitychange`)   |
| Window loses focus        | `blur` event while in fullscreen (e.g. alt-tab)                    |
| Exiting fullscreen        | Browser's built-in **Fullscreen API** (`fullscreenchange`)         |
| Copy / paste / devtools shortcuts | Blocked + logged via `keydown`/`copy`/`paste` listeners     |

After **8 violations**, the exam auto-submits and is marked "Terminated".
Everything runs client-side in plain JavaScript — no external libraries,
no CDNs, no camera access.

## Tech stack

- **Backend:** Python + Flask, using the **built-in `sqlite3`** module for storage.
- **Frontend:** Plain HTML/CSS/JS, no build step, no dependencies.

## Option A — Run locally

1. `pip install -r requirements.txt`
2. `python app.py`
3. Open:
   - Student portal: **http://127.0.0.1:5000/login**
   - Admin dashboard: **http://127.0.0.1:5000/admin**

The SQLite database (`database.db`) is created automatically next to
`app.py` on first run, pre-loaded with 10 sample multiple-choice questions.

## Option B — Deploy to Vercel

This project is already structured for Vercel:

```
exam_proctor/
  api/index.py     <- serverless entrypoint Vercel calls
  vercel.json       <- routes /static/* to static hosting, everything else to the function
  app.py            <- the actual Flask app
  templates/, static/
```

### Steps

1. Push this folder to a GitHub repo (or use the Vercel CLI directly on the folder).
2. **Using the Vercel CLI** (fastest for a quick test):
   ```bash
   npm i -g vercel      # if you don't have it already
   cd exam_proctor
   vercel               # follow the prompts, accept defaults
   vercel --prod        # deploy to production once you're happy
   ```
   Or **using the Vercel dashboard**: "Add New Project" → import the repo →
   it will detect `vercel.json` and deploy automatically. No extra config needed.
3. Once deployed, your URLs will be:
   - Student portal: `https://<your-project>.vercel.app/login`
   - Admin dashboard: `https://<your-project>.vercel.app/admin`

### ⚠️ Important limitation on Vercel: the database will NOT persist

Vercel functions are **serverless** — the filesystem is read-only except
for `/tmp`, and `/tmp` is wiped and reset constantly (different function
invocations may even land on completely different machines). This project
is configured to write the SQLite file to `/tmp` so it **won't crash** on
Vercel, but that means:

- Student records, answers, and violation logs can disappear at any time
  (e.g. between a cold start and the next request).
- Two people using the app at the same time might hit different server
  instances with different databases.

This is fine for a **quick demo or UI walkthrough** on Vercel, but **not**
for running a real exam with real students. For a real deployment, swap
the `sqlite3` calls in `app.py` for a proper hosted database, for example:
- **Vercel Postgres** or **Neon** (serverless Postgres, easy Vercel integration)
- **Supabase** (Postgres + easy REST/SDK)
- **Turso** (SQLite-compatible, but genuinely persistent/distributed)

If you want, this can be adapted to one of these — just say which one and
whether you already have an account/connection string.

### Set a real secret key

Locally the app uses a hardcoded dev secret key, which is fine for
localhost. On Vercel, set an environment variable so sessions are signed
with a proper secret:

- In the Vercel dashboard → Project → Settings → Environment Variables:
  add `SECRET_KEY` with a long random value.
- `app.py` already reads this via `os.environ.get("SECRET_KEY", ...)`.

## Customizing

- **Questions:** edit the `sample_questions` list in `app.py` (`init_db()`).
  Delete `database.db` locally (or just redeploy on Vercel, since /tmp
  resets) to reseed from scratch.
- **Exam duration:** change `EXAM_DURATION_SECONDS` in `templates/exam.html`.
- **Violation threshold before auto-submit:** change `TERMINATE_THRESHOLD` in
  both `app.py` and `templates/exam.html` (keep them equal).

## Notes / Limitations

- This is a **demo-grade** project — there is no password auth for students
  or the admin panel. Don't expose the admin dashboard publicly without
  adding authentication first.
- Browser-side detection (tab switch, fullscreen exit, etc.) can be disabled
  by a technically sophisticated user. For higher-stakes exams, pair this
  with a human proctor reviewing the flagged timeline, and consider a
  persistent database as described above.
