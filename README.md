# Codex Review Team

[简体中文](README.zh-CN.md) · [Download for Windows x64](https://github.com/Gordontbemean/codex-review-team/releases/download/v0.3.0-beta.1/codex-review-team-v0.3.0-beta.1-windows-x64.zip) · [Checksums and source](https://github.com/Gordontbemean/codex-review-team/releases/tag/v0.3.0-beta.1) · [MIT](LICENSE)

Preview which Codex model would handle a new task. Then check whether the draft still says what the evidence supports. The launcher and the review tools work independently.

> **v0.3.0 Beta 1** · The offline demo works without an account. We ran read-only account checks and opened empty sessions on one Pro-family account. We used simulated data for Plus and other plans. **Live GPT text generation, live English editing and the full Claude and Gemini review workflow through Antigravity remain untested.**

## Try it in a minute

1. Download the **Windows x64** ZIP above. Compare its SHA-256 with `SHA256SUMS.txt` on the release page. [How to verify your download](docs/build.md)
2. Extract the entire ZIP into a short local folder. Open **`Demo.cmd`**. Use the arrow keys to step through four examples. No sign-in, installation or model request is needed.
3. To preview your own task, install Codex, sign in with ChatGPT and open **`Start.cmd`**. Leave **Preview only** selected. **Check session** opens an empty thread without sending your task.

For a Start menu shortcut, double-click **`Install.cmd`**. It installs a separate copy for your Windows user. To remove it, close the app and run **`Uninstall.cmd`** from the original extracted download. Keep that folder. Your jobs and review history stay on the computer. The package includes Python and Tk. Install Codex and, optionally, Antigravity separately.

![The offline tour shows the model, reasoning effort and remaining allowance for a simulated Plus account.](docs/preview.svg)

### What changes as the allowance falls?

The first three screens use the real selector with a simulated Plus account and an example model catalogue. The second and third show how the task affects model choice at the same remaining allowance.

| Task | Remaining | Simulated selection |
| --- | ---: | --- |
| Explain a signal amplifier | 76% | Sol · Medium |
| Explain the same amplifier | 18% | Terra · Medium |
| Review the final lab report | 18% | Astra · Max |

The launcher checks the plan, visible models, supported reasoning levels and reported usage windows. At 10% or less it reserves the remaining allowance for technical and formal tasks. If no model meets the minimum for a task, it pauses. You can raise the minimum yourself. See [selection rules and limitations](docs/routing.md).

**If you need to avoid spending credits**, leave Preview only on. Account checks may contact OpenAI. Sending text or working in a project terminal can use your allowance and existing credits. The launcher cannot guarantee a zero-credit turn.

## Check a draft

An amplifier model predicts **20.0 mV**. A polished sentence says the output was *measured*. The number survived the edit, but the evidence changed. The demo flags this claim and a separate calculation error.

![The demo catches a change from prediction to measurement. Both external reviewers are pending.](docs/checks.svg)

The desktop launcher handles task selection and drafts. For formal review, use the [command-line workflow](docs/workflow.md). Choose the files yourself, inspect the checker before executing it and authorise each external review. The optional [Codex skill](skills/codex-review-team/SKILL.md) guides an agent through these steps.

```mermaid
flowchart TD
    A[Preview a new task] --> B{Use Codex?}
    B -->|Confirm| C[Generate a draft]
    B -->|Bring your own draft| D[Edit and check the claims]
    C --> D
    D --> E[Freeze the files and run a trusted local check]
    E -->|Pass and authorise sharing| F[Claude review]
    E -->|Pass and authorise sharing| G[Gemini review]
    F --> H{Both pass on the same version?}
    G --> H
    H -->|No| I[Hold delivery and inspect findings]
    H -->|Yes| J[Read both reviews and inspect the files]
    J -->|Accept| K[Copy locally and verify the delivered files]
```

Both reviewers receive the same approved material. Neither sees the other’s verdict. If only one can run, its valid result can wait for the other. A missing model ID leaves the review unverified. **`MATCH`** confirms the approved filenames and bytes. You still need to open the final files and judge the work.

## Run from source

Use PowerShell in the extracted source folder with Python 3.12–3.14. These commands run locally without Codex, Antigravity or a package install.

```powershell
$entry = ".\review_team\__main__.py"
python -B -I -S $entry smart tour --json
python -B -I -S $entry demo
```

Expect `SIMULATED` and `DEMO_OK`. The example writes zero approval records. To open the offline tour with Tk, replace `--json` with `--lang en`. See [source installation, testing and builds](docs/build.md).

## Common questions

**Will it change my existing Codex chats?**

It selects a route for new requests that start here. Your current conversations and global model preferences stay as they are.

**Does the app rewrite a document automatically?**

You or a separate editor prepare the rewrite. The toolkit compares aligned statements for changes in quantities, units, references and claim strength. A human reader still needs to check the meaning.

**Can I skip one reviewer when its quota runs out?**

You can keep working on a draft. Formal delivery stays blocked until both reviews pass on the same checked files. There is no automatic retry or upload.

**What leaves the computer?**

The demo stays local. Account discovery can contact OpenAI. Sending a task shares its full text. An authorised external review sends selected evidence and any approved images via the Antigravity CLI. Read [Security and privacy](SECURITY.md) and [Reviewer setup](docs/antigravity.md) first.

Independent community project. [Origins and third-party notices](docs/provenance.md) · [Beta notes](docs/release.md)
