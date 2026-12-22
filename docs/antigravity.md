# Antigravity subscription reviews

**Beta status.** The full live Claude and Gemini review workflow has not yet been tested. The offline walkthrough never contacts either reviewer.

Use this optional transport only when the user has explicitly authorised an
external review of the selected material under an existing personal subscription.
The review sends the packet and any supplied images to the provider. Exclude
secrets, private records and anything the user has not approved for sharing.

## Before enabling reviews

1. Install a trusted Windows build of the official Antigravity CLI and sign in
   separately. Confirm the intended personal account and **disable extra credit
   spending and paid overages** in your account or CLI. If you cannot verify
   those controls, leave external reviews disabled.
2. Prefer an absolute path to `agy.exe`. Discovery uses only absolute entries
   on `PATH` and skips the current working directory. Check that the remaining
   entries are trusted. The adapter does not verify executable signatures.
3. Check that the selected model is available. The default IDs are
   `claude-opus-5-5-high` and `gemini-4-carbon-high`. Names and availability
   can change. The adapter never switches models on its own.

## What the adapter checks

Availability checks can contact the service. Before each review the adapter
checks the exit status of `login --status`, looks for the exact model ID in
`models`, and reads `usage --json`. It requires **more than 10% remaining**
in both the five-hour and weekly windows for the selected pool (`3p` for
Claude, `gemini` for Gemini). Each window needs one enabled bucket with a
valid fraction and a future, timezone-aware reset time. A full five-hour
bucket may omit its reset time.

The 10% threshold applies before dispatch. Concurrent use or one large request
can take the balance below it. The adapter requests `useG1Credits: false`
for the session, passes no API keys and never changes account settings.
The CLI and provider enforce billing. These checks cannot independently
confirm the subscription tier or guarantee the final charge.

## Isolation and evidence

The CLI receives a temporary workspace containing only `packet.txt` and
numbered PNG or JPG copies. Session settings deny writes, commands, MCP,
browsing and access outside the workspace. The adapter checks the input
copies for changes and removes its temporary directory on exit. These
controls depend on the CLI. They provide no OS sandbox, and the CLI or
service may retain its own history.

The adapter passes `--json-schema` and requires a successful response,
agreement between the JSON answer and `structured_output`, and a non-empty
string token. The caller checks the expected token and review requirements.
`requested_model` records the ID passed to `--model`. If the CLI supplies
top-level `model` or `model_id` metadata, each value must match exactly.
Without either field, `reported_model` stays `None` and response identity
remains unverified. A favourable reply with no reported model becomes
`UNVERIFIED`. It cannot count towards `REVIEW_PASS`. The same model is
not requested again automatically. Inspect any objection even when the
reply is incomplete. No private database is inspected.

Failures raise a sanitised `ReviewError` on review. Its `received` flag marks
an unusable reply. The suggested `retry_after` delay is at least 60 seconds.
The adapter never retries automatically. Tests simulate the CLI and do not
establish compatibility with a live account or CLI release.
