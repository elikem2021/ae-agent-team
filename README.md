# AE agent team

A call prep agent for account executives.

24 hours before a sales call, it researches who you're meeting and puts a prep note in your Google Drive.

## What it does

- Watches your Google Calendar for upcoming calls
- Reads your email history with the guests
- Researches the people and their company
- Writes a Google Doc with a goal, agenda, who's on the call, where the deal stands, questions to ask and risks to watch for
- Cites a source for every fact about a person or company
- Skips any meetings you mark as private

## Try it

This runs a sample deal with no accounts connected. It needs an `ANTHROPIC_API_KEY` or the Claude Code CLI.

```
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m callprep.run --sample
```

## Use it with your calendar

1. Connect Google Calendar, Gmail, Google Drive, Google Docs and Exa in [Composio](https://composio.dev).
2. `cp .env.example .env` and add your Composio consumer key.
3. `cp config.example.toml config.toml` and fill it in.
4. Run `python -m callprep.run` every hour with cron.

Built with Python, Claude and Composio by [Eli Agbodovie](https://www.linkedin.com/in/eli-agbodovie). MIT licensed.
