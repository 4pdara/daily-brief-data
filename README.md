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

## Daily Telegram brief

The workflow sends a Hebrew summary to a private chat after publishing the day's data.
If collection or publication fails, the message links to the failed run.

1. Open [BotFather](https://t.me/BotFather), create a dedicated bot with `/newbot`,
   and save its token as the repository's `TELEGRAM_BOT_TOKEN` secret in
   **Settings → Secrets and variables → Actions**.
2. Open a private chat with that bot and press **Start** or send `/start`.
3. On `main`, run **Actions → Collect brief data → Run workflow** with
   **Show the private Telegram chat ID after sending /start** checked. Copy
   the ID from the **Show private Telegram chat ID** step. The setup run reads
   recent bot updates and displays only the chat ID when exactly one private
   chat sent `/start`.
4. Store the ID as the `TELEGRAM_CHAT_ID` repository secret. Run the workflow
   again with the setup option unchecked to verify delivery.

With both secrets absent the workflow skips Telegram delivery. Keep the bot
token in GitHub Secrets and use a private chat because the message contains
information from private repositories.
