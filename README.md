# AE agent team

An agent that does the prep work before a sales call.

## Call prep

Every hour it looks at your calendar. When a call is less than 24 hours away, it reads your email history with the guests, researches their company, and saves a prep note as a Google Doc in your Drive. The note has one goal, a timed agenda, who is on the call, where things stand, questions to ask, and what you still don't know.

See a full note without connecting anything (the accounts and people are made up):

```
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m callprep.run --sample
```

This needs either an `ANTHROPIC_API_KEY` or the Claude Code CLI.

## How it works

```
Google Calendar -> which events are calls? -> Gmail + web research -> Claude -> source check -> Google Doc
```

Calendar, Gmail, web search (Exa), Drive and Docs all go through one [Composio](https://composio.dev) MCP connection.

- **Finding calls.** An event counts if it has an outside guest or a meeting link. Scheduling tools often add the same meeting two or three times, so entries with the same start time and a shared guest become one note.
- **Late bookings.** It preps everything starting in the next 24 hours, not only calls at the 24-hour mark, so a call booked for this afternoon still gets a note. A rescheduled call gets a new one.
- **Sources.** Each fact about a person or company has to cite an email, page or invite. Code removes any that don't, and the run reports how many. This checks that a source was cited, not that the model read it correctly, so read the note before you rely on it.
- **Failures.** If email or web search fails, the note says so under "Not known yet". If saving fails, the next run tries again. The command exits non-zero when anything went wrong.

## Privacy

- Add your lawyer, doctor or anyone else to `never_prep_domains`. Those meetings are dropped before any search or model call, and their titles stay out of the logs. The calendar itself still has to be read to spot them.
- Only eight Composio tools can be called, set in `callprep/composio.py`. None can send, share or delete.
- The model has no tools. It reads text written by other people, so it can't act on instructions hidden in an invite or email.
- Email excerpts are sent to Claude and guest names and company domains to Exa. Turn off `use_gmail` or `use_web` if that isn't acceptable where you work.

## Using it with your accounts

1. In Composio, connect Google Calendar, Gmail, Google Drive, Google Docs and Exa. Without Google Docs, notes are still saved but as plain text.
2. `cp .env.example .env` and add your Composio consumer key (starts with `ck_`).
3. `cp config.example.toml config.toml` and fill it in.
4. `python -m callprep.run --list` shows which events it would prep, without writing anything.
5. Run it hourly, for example with cron:

```
5 * * * * cd /path/to/ae-agent-team && .venv/bin/python -m callprep.run >> callprep.log 2>&1
```

Tests: `pip install pytest && pytest`

Built by [Eli Agbodovie](https://www.linkedin.com/in/eli-agbodovie). MIT licensed.
