# daily-brief-data

Private automation repository for the Telegram briefs. Keep this repository private.

The primary GitHub Actions schedule is Sunday through Thursday at 08:07 Israel time, with fallback attempts at 08:37 and 09:17. GitHub may delay or skip any of these triggers. The workflow reads repositories owned by 4pdara with the
read-only `BRIEF_TOKEN`. It stores a temporary JSON file on the runner just
long enough to format and send the Hebrew work brief to the private Telegram
bot. It does not commit, push, cache, or upload a backup of the report. GitHub
keeps its normal run status and logs. No report data is stored in the delivery receipt. The news and model-watch workflows are separate.

## Daily Telegram brief

The workflow sends a Hebrew summary only after collection succeeds. A successful
Telegram receipt step suppresses subsequent sends on the same Israel date. The
report watermark uses the collection timestamp of the last confirmed complete
delivery, whether scheduled or dispatched. A partial delivery does not advance
that watermark. When there is no verified receipt, the initial lookback is
seven days; the history lookup is bounded to 30 days. If receipt history cannot
be read, sending stops rather than risking an unchecked duplicate.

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
