# daily-brief-data

Private automation repository for the Telegram briefs. Keep this repository private.

The workflow runs Sunday through Thursday at 08:07 Israel time and reads repositories owned by 4pdara with the
read-only `BRIEF_TOKEN`. It stores a temporary JSON file on the runner just
long enough to format and send the Hebrew work brief to the private Telegram
bot. It does not commit, push, cache, or upload a backup of the report. GitHub
keeps its normal run status and logs. Old tracked reports are historical; their
Git history was not changed. The news and model-watch workflows are separate.

## Daily Telegram brief

The workflow sends a Hebrew summary to the private chat after collecting the
day's data. If collection fails, the message links to the workflow run.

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
