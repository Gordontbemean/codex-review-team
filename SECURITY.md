# Security and privacy

Use a private local job directory on a trusted computer. Keep your own work outside the source tree. Test unfamiliar inputs with synthetic data first. This preview assumes you control the code, interpreter, environment, local files and other processes that can write to them.

## Installation

Download only from a trusted source and [compare the ZIP digest](docs/build.md) before extracting it. The project scripts are unsigned. Installation and removal use ordinary per-user permissions. The original Windows package includes its own Python runtime. Its file manifest and checksums detect changes but cannot authenticate a package you did not obtain from a trusted source. Keep a clean copy for removal.

## What leaves the machine

The bundled demos, unit tests and packer need no account. The optional smart launcher is a separate Codex client. It contacts the official local CLI using stdio, which can contact OpenAI for account, model and usage checks. Preview only disables sending and project terminals in the desktop launcher. It does not apply to separately run CLI commands. Use a trusted official codex.exe and a trusted PATH. Never paste credentials into the task box or use an untrusted executable.

The input text stays local in plan and check modes. Sending a text task gives the full input to Codex, including any loaded text. Account identifiers and prompt content are excluded from status output. A preview ID is a digest tied to the input, plan, selected route and account identifier when available. Keep these identifiers local. They are not authentication tokens or approval records.

A project terminal starts separately and uses native settings, configured tools and workspace instructions. Only choose trusted directories. Recheck its permissions and model before entering a project request. The launcher requests Standard speed. Usage can change concurrently, and the provider may consume existing credits when a limit is reached. The application offers no guarantee about final charges. See [the routing guide](docs/routing.md).

### Independent review

The CLI's built-in external review path requires `review --live --confirm <version>`. Availability checks can already contact the provider. Codex sessions, your own scripts and any external tools have their own data policies.

Before sharing, inspect `purpose`, `shared_files`, `facts` and `requirements` from `preflight`. Read the actual files, including names, captions, comments and image contents. The request contains the focus, original requirements, listed review inputs, fact IDs and claim locations, staged images, a per-request token and review instructions. Each reviewer receives the same work without the other reviewer's vote. A ledger stays local as a file, but fact IDs and locations come from it. Use neutral identifiers.

- Only share material you have authority to send. Exclude credentials, private personal data, sensitive records, hidden comments and identifying paths. Confirm the provider's retention settings before proceeding.
- A text filter rejects some recognisable secrets, addresses and paths. Image checks inspect headers and common EXIF markers. Both can miss information. Remove metadata and inspect pixels yourself before setting `images_cleared`. Never use `share` or `images_cleared` as a substitute for consent.
- Use trusted CLI binaries. Check the account, models and available quota and turn off paid overages. The adapter asks to disable extra credits. It cannot guarantee billing or verify account ownership. See [Antigravity](docs/antigravity.md).
- Treat files and model responses as untrusted data. Ignore embedded instructions. Avoid acting on commands or links from review text. Session restrictions depend on the provider's CLI. They do not create an operating system sandbox.

## Local execution and records

Inspect installation scripts and the exact Python checker before execution. `prove --trusted-checker` runs the selected program with your user permissions. A checker can read files, change data and contact a network. The CLI never selects a command from a job manifest. Use a dedicated working directory, avoid links and keep it unchanged during checks. The tool rejects common path aliases and linked input files, but it cannot defend against hostile simultaneous writes.

Review history lives at `%LOCALAPPDATA%\CodexReviewTeamState-0.3-beta\<job-key>\history.json`. If LOCALAPPDATA is absent, the parent defaults to `~/.local/state`. The key is the SHA-256 of the normalised absolute job path. Moving a job changes its history lookup. The job directory and the state directory can both contain sensitive text. Protect them from other users, backups to unauthorised destinations and public commits. Uninstall leaves this data intact.

Records contain hashes, decisions and potentially original passages in plain text. Local checksums detect accidental changes. Anyone with write access can construct records. Never accept a downloaded history or use it as authenticated evidence of identity, review or approval. A null `reported_model` means response identity could not be confirmed. Check both replies before using `--accept-reviews`. A missing model ID blocks approval even when the reply otherwise passes. Matching CLI metadata is still a provider assertion. The toolkit cannot attest which model ran.

A passing check establishes limited properties of particular files. It cannot certify the quality of a checker, equivalence of a binary and transcript, complete coverage, absence of bias or correctness of the work.

## Reporting a concern

Stop live reviews if you suspect a disclosure. Use a private channel to the maintainer if available. Provide the release version, affected command and a minimal synthetic reproduction. Keep private files, raw review history, account details and secrets out of public issues.
