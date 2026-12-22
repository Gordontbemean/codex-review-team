# How automatic model selection works

**Scope.** The launcher selects a model for a new task. Opening it does not change your subscription, existing conversations, global preferences, skills or schedules. Use the ordinary review commands for the evidence ledger and independent sign-off. Those commands do not depend on the router.

## First run on Windows

The [Windows package](build.md) includes Python and Tk. Open `Demo.cmd` for a completely offline tour or `Start.cmd` for account discovery. The instructions below cover a source checkout with Python 3.12–3.14 and Tk. Live selection also requires the official Codex client, ChatGPT sign-in and network access. Use a trusted installation and a trusted project folder. No separate Python dependencies or API key are needed.

Open `Start-Smart.cmd` in the source folder. If Python is outside PATH, choose a trusted `python.exe` in the file picker or replace `python` below with its full path. To keep using that interpreter, install once with `.\install.ps1 -PythonExe "C:\path\to\python.exe"` using its actual path. The installed `Start-Smart.cmd` launches the verified Python through `run.ps1`. No PATH change is needed. The automated `--check` option never opens a picker or a window. Use `--lang zh` for Chinese or `--lang en` for English.

```powershell
$tool = ".\review_team\__main__.py"
python -B -I -S $tool smart ui --lang en
```

The application starts with **Preview only** selected. This disables **Send to Codex** and **Project terminal**. Keep it selected if you have no authorisation to send text or use credits. Account discovery still runs at startup. If the client supplies no account identifier, only preview and session checks are available.

1. **Refresh account** reads the active ChatGPT plan, provider usage windows and compatible models. The display shows remaining percentages. Times use the computer's local time zone. This is a snapshot. Use Refresh to check it again at any time. After an answer, the displayed allowance is the last reading before dispatch.
2. Enter one task at a time or load UTF-8 text. Combining tasks selects the highest recognised level. The preview updates locally. Select a minimum to raise the level if the task is more consequential than the preview suggests.
3. **Check session** starts an empty ephemeral Codex thread and verifies the returned model, effort, speed, provider and read-only settings. It sends no task text and requests no model answer.
4. **Send to Codex** asks for confirmation before sending the entire input as a new single-turn text request. It rechecks the plan, selection and quota. If the plan, account binding, selection or remaining allowance band changes, the app pauses dispatch and updates the preview. A conflicting quota notification during the last usage check also stops the request. Check the new selection and confirm again. Failed account checks require a refresh. No automatic retries. Follow-up text does not inherit previous answers.
5. **Project terminal** opens the official Windows CLI in a trusted folder you choose, with the selected defaults. The terminal starts read-only with on-request approvals. Confirm the settings there before entering project instructions. The text used for routing stays in the launcher to avoid exposing it as a process argument. The user's usual native Codex settings, instructions and workspace controls apply there. Open a fresh routed session to reselect for another task.

The review toolkit never treats a response as evidence of approval. If a task requires formal release, follow [the evidence and delivery steps](workflow.md). Normal release still needs Claude and Gemini reviews of the exact candidate, local proof, user acceptance and output verification.

## Selection policy

These rules express the project's preferences. The provider determines actual access and costs. The client obtains the plan with `account/read`, filters `model/list` to visible, recognised text models with advertised efforts and reads `account/rateLimits/read`. The current Codex bucket takes precedence over the legacy snapshot. A conflicting plan, an unavailable ordinary-usage flag, an exhausted or stale window, an unknown account, a metered-only seat or missing evidence pauses dispatch. Missing usage is never treated as a full allowance. No automatic reset, purchase, account change or API-key fallback.

For each model the lowest remaining percentage across account windows, applicable personal caps and model-specific windows determines its available allowance. A weekly window may appear on its own. A five-hour reset cannot refill a weekly allowance. The launcher also excludes recognised models with their own exhausted or unverified quota bucket.

| Local task level | Examples | Selection when the account offers it |
| --- | --- | --- |
| Quick | Short translation, spelling, arithmetic | Luna at low effort, then compatible economical alternatives |
| Routine | An ordinary explanation or planning task | Sol at medium on Plus, usually high on Pro and managed workspaces. Basic plans and windows with 25% or less prefer Terra at medium. |
| Technical | Debugging, analysis, derivations, long material | Astra at high or higher, preferring extra high for Pro |
| Formal | Final work, assessed work, high-stakes advice or release | Astra with at least extra high. Prefer Max, or Ultra only on Pro when advertised. |

For routine work, a balanced Sol choice requires more than 25% on that specific model and a supported reasoning level. At 10% or less, quick and routine requests skip that model. If the account itself reaches this threshold, both kinds of request pause. A technical or formal request keeps its minimum. An exhausted window pauses all requests. These thresholds do not predict the cost of the next turn. The complete ordered fallback lists and account mappings are in [routing.py](../review_team/routing.py). New model names require evaluation and an explicit update. Different subscription names can lead to the same choice.

**Limits.** Local rules use English and Chinese phrases and text length. They do not understand every language, intent or file. A short ambiguous request usually gets Routine. Use Formal explicitly for consequential work if necessary. A routing choice cannot guarantee writing quality or correctness. This programme cannot switch an already running desktop conversation.

## Command line

The offline demo uses synthetic examples and never authenticates. Real status, planning and checks require a compatible app server. Add `--codex "C:\path\to\codex.exe"` to point to a trusted executable. Never supply credentials.

```powershell
$tool = ".\review_team\__main__.py"
python -B -I -S $tool smart demo
python -B -I -S $tool smart tour --json
# The following read-only checks can contact OpenAI.
python -B -I -S $tool smart status
'Translate: good evening' | python -B -I -S $tool smart plan
'Final lab report' | python -B -I -S $tool smart check
```

The UI requires the current preview to match before sending. On the CLI, an unpinned invocation chooses from the current state. To pin a previous choice use `--expect` with the local `preview_id`. This checks the exact input, selected route, plan, account identifier when supplied and remaining allowance band. A changed input or binding pauses the operation.

For non-ASCII text use `--file` with a UTF-8 text file. The input limit is 60,000 characters. No prompt belongs in the command line. The following examples are commented out because they send a request or open an interactive terminal.

```powershell
# $pick = python -B -I -S $tool smart plan --file .\question.txt --minimum deep | ConvertFrom-Json
# python -B -I -S $tool smart ask --file .\question.txt --minimum deep --expect $pick.preview_id --send
# python -B -I -S $tool smart project --file .\brief.txt --folder "C:\work\my-project"
```

`--minimum` accepts `auto`, `quick`, `routine`, `deep` or `final`. It cannot force a lower classification. Exit 0 means the command completed, 2 means invalid arguments and 3 means paused. Inspect `status`, `block`, `model`, `effort` and `speed`. All smart outputs have `approval: false`. A stopped or failed request may already have used allowance. Check usage before trying again.

## Privacy, billing and compatibility

Only send content you are allowed to share. A selected input file becomes the entire prompt. Review it first. Account checks use the CLI's authenticated session and may contact OpenAI. This toolkit does not read credential files, request passwords, store user prompts in a routing database or include account identifiers, raw provider errors or credit balances in status reports. Codex may load applicable instructions and maintain its own service and diagnostic records. An ephemeral thread is not a promise of zero provider retention. See [Security](../SECURITY.md).

The text session requests Standard speed, no escalation, a read-only sandbox, no tool use and a fresh working directory. A mismatch in returned settings stops dispatch. A reported reroute or interactive tool request interrupts the text client. Session checks confirm settings at creation, not the identity of a model that generated a later response. An interactive terminal has a separate lifecycle. Its opening only confirms that the process started.

The client requires positive reported allowance and explicit confirmation of ordinary included usage. The provider controls actual billing. A concurrent request or a single long task can exhaust a window. Codex may then consume existing credits. The app server does not offer a verified per-turn zero-credit guarantee here. If you require one, use `smart demo`, `status`, `plan` or `check` and avoid inference until you can verify your billing controls.

The beta was tested against Windows Codex CLI 0.180.0-alpha.5 for **read-only discovery and empty sessions on one Pro-family account**. Other plan examples are synthetic. Live generation, live editing and end-to-end independent reviews remain untested. The app-server protocol can change. Some installations advertise fewer models or omit usage information. This preview fails closed when relevant evidence is missing.

## Official references

- [App server protocol](https://learn.chatgpt.com/docs/app-server) documents the account, catalogue, rate-limit, thread and turn interfaces.
- [Choosing a model](https://help.openai.com/en/articles/20001354-choosing-a-model-in-chatgpt) describes differences in reasoning levels and account access.
- [Pricing](https://learn.chatgpt.com/docs/pricing) and the [rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business) explain how speed and usage affect allowance and credits.
- [Shared limits](https://help.openai.com/en/articles/20001625-understanding-chatgpt-and-codex-shared-usage-limits) describes the five-hour and weekly windows.
