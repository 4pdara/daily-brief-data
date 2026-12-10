# daily-brief-data

Private data hub for the morning brief.

A nightly GitHub Action in this repo reads **all repositories owned by 4pdara**
(public and private, including repos created later) using a read-only
fine-grained token (`BRIEF_TOKEN`), and commits the collected data here:
repo list, recent commits on all branches, active branches, open issues and PRs,
recent Actions runs, recent releases, and TODO/FIXME notes in changed files.

The scheduled morning-brief task has only this repo attached and reads the data
from it, so new repos are covered automatically with nothing to attach by hand.

**This repo must stay private.** It contains commit messages, issues and build
status from private repositories.

- Schedule: `17 22 * * *` (UTC) = 00:17 winter / 01:17 summer Israel time every day, plus manual `workflow_dispatch`
- Reads other repos with `BRIEF_TOKEN` (read-only); writes here with the
  workflow's own `GITHUB_TOKEN`

## Daily email

The workflow sends a Hebrew summary after committing the day's data. If collection or
publication fails, the email links to the failed run. The email goes to the same Gmail
address that authenticates to Gmail SMTP.

In **Settings → Secrets and variables → Actions**, add these repository secrets:

- `BRIEF_GMAIL_ADDRESS` — your Gmail address.
- `BRIEF_GMAIL_APP_PASSWORD` — a [Google App Password](https://myaccount.google.com/apppasswords) for that address. Google requires 2-Step Verification for app passwords.

The workflow skips email delivery when both secrets are absent. After adding them,
run **Actions → Collect brief data → Run workflow** on `main` and check the inbox.
A successful email step means Gmail accepted the message.
