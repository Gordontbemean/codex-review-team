# From a brief to a local delivery

Use one job per set of deliverables. Keep the job outside the toolkit. Start with the [synthetic gain example](../examples/gain/job.json) in PowerShell from the source directory.

```powershell
$entry = ".\review_team\__main__.py"
$work = Join-Path $HOME 'review-demo'
$job = Join-Path $work 'job.json'
python -B -I -S $entry --version
python -B -I -S $entry init $work
python -B -I -S $entry preflight $job
```

Skip `init` if you already created the demo. A new directory's parent must exist. Replace the example files and checker for real work. In a Codex session the optional Codex Review Team skill guides the lead through planning, editing and checking. The review commands work on files you supply. The separate `smart` commands can open a Codex session.

## 1. Define the scope

Use UTF-8 files, relative paths with forward slashes, and ordinary local files. Avoid symbolic links, junctions, hard links and file names that differ only by case. Use this shape for `job.json`.

```json
{
  "brief": "brief.txt",
  "purpose": "Check the calculation independently and distinguish a prediction from a measurement.",
  "share": "synthetic",
  "makers": ["gpt"],
  "files": ["measurements.json", "report.txt"],
  "artifacts": [{"source": "report.txt", "target": "report.txt"}]
}
```

| Field | Contract |
| --- | --- |
| `brief` | A .txt or .md file. Start each non-empty line with R1, R2, … and a space. Use consecutive numbers for up to 24 requirements. |
| `purpose` | A short reviewer focus, up to 2,000 characters. It will be shared. |
| `share` | `synthetic`, `public` or `cleared`. Verify authority to send each item separately. |
| `makers` | A non-empty list of the actual creators, `human` or `gpt`. This two-family workflow requires Claude and Gemini to be independent of preparation. |
| `files` | List 1–39 review inputs, excluding the brief. Include text evidence even when reviewing images. The program stages only the listed review material and review instructions. |
| `artifacts` | Declare 1–48 files. Give each a distinct source and one plain target name with the same extension. See binary files below. |

The full list of supported text extensions is `TEXT` in [packet.py](../review_team/packet.py). The text budget including the brief is 175,000 bytes. Each image must be a cleared PNG or JPEG up to 6,000,000 bytes, with 28,000,000 bytes for all images. Inspect them, remove metadata and add `"images_cleared": true` at the top level if using images. Keep identifying information out of the text, names and image pixels. Reviewers see numbered image copies and need accompanying text for quotations.

## 2. Check claims and English edits

Create [quality.json](../examples/gain/quality.json) beside the job. Keep it and the original text out of `files`.

- `countercheck` records a specific `risk`, the `test` performed, the result `observed` and a supporting `file` and `quote`. Try to disprove the most important claim. Use a contiguous passage of 4–340 characters. Whitespace is normalised.
- `facts` lists up to 48 pivotal numbers. Each needs a unique safe `id`, requirement `r`, reviewed `file`, unique contextual `quote` and decimal strings `value` and `tol`. Give the exact `unit` or an empty string for a dimensionless value. Include the full signed quantity in the quote. A tolerance must be non-negative and no more than half the last displayed place. For 20.0 mV that is 0.05 mV. Without quantities, set `"facts": []` and explain why in `no_numbers`.
- `edits` pairs each edited `file` with a local `before_file`. Align each original statement with its revision, one per non-empty line. Run the editor before freezing the files. Resolve changed units, numbers, citations and claim strength by checking the evidence. For work without an edit, set `"edits": []` and give a reason in `no_edit`.

The standalone `edit` command takes a separate JSON file such as the following. The example triggers an issue even though the number is unchanged.

```json
{"segments":[{"id":"output","before":"The predicted output was 20.0 mV.","after":"The measured output was 20.0 mV."}]}
```

```powershell
python -B -I -S $entry edit .\segments.json
```

These are screening checks. A misleading rewrite can pass a pattern check. Have a fresh reader compare the final claims against the source.

## 3. Prove the result locally

Read [the example checker](../examples/gain/check.py) and inspect the copy in your job before running it. A checker is ordinary Python code with your permissions. Use a self-contained, trusted program that derives the answers independently from the reviewed inputs. Only listed material and the checker itself are tracked. Additional dependencies, external services and changing data are outside the proof.

```powershell
Get-Content -LiteralPath (Join-Path $work 'check.py') -Encoding UTF8
python -B -I -S $entry prove $job --trusted-checker check.py
python -B -I -S $entry status $job
```

The checker runs with the job directory as its working directory, isolated Python flags and a 180-second timeout. Exit non-zero on discrepancies. On success, emit one UTF-8 line per fact. Omit FACT lines for a job without quantities.

```text
FACT {"id":"output","value":"20.0","unit":"mV"}
```

The candidate `version` covers the tool and policy versions, job definition, brief, review inputs, local ledger, pre-edit files and output bytes. A separate proof records the checker path, checker hash and stdout hash. Keep the checked job in place. After edits repeat `preflight` and `prove`. A successful check returns `CHECK_OK`. Without live reviews `status` then returns `DRAFT`.

### Binary files and archives

A supported text or image deliverable must itself be a listed review input. A PDF, ZIP or other binary requires one or more listed review copies. For example, an item in `artifacts` might look like this.

```json
{"source":"export/report.pdf","target":"report.pdf","copies":["report.txt","page1.png"]}
```

A ZIP entry also requires `members` listing every non-directory member by its exact internal name. The toolkit checks the list, paths, duplicates, file integrity and some direct copies of private job material. Inspect nested and hidden content yourself. The maximum size per deliverable is 100,000,000 bytes.

For each binary, have the trusted checker verify the actual relationship, for example by comparing freshly extracted text and rendered pages with all review copies. Only then emit one BIND line with the target name and lowercase SHA-256 of the exact bytes of each file. Replace the placeholders below.

```text
BIND {"target":"report.pdf","sha256":"<pdf hash>","copies":{"report.txt":"<text hash>","page1.png":"<image hash>"}}
```

The CLI checks this declaration against file hashes. It cannot read the PDF for you. Printing hashes alone would leave content equivalence untested. If you cannot verify the copies, stop before release.

## 4. Optional live reviews

Read [security and privacy](../SECURITY.md) and [Antigravity setup](antigravity.md). Account access, usage and model identifiers depend on your installation. Compatibility with a real account remains unverified in this preview.

Inspect `purpose`, `requirements`, `facts` and `shared_files` and their contents. Confirm that sending the material to both reviewers is authorised and extra spending is off. Only then remove the comment marker on the live command and use the full 64-character version from `preflight`.

```powershell
$version = Read-Host 'Reviewed version hash'
# python -B -I -S $entry review $job --live --confirm $version
python -B -I -S $entry status $job --receipts
```

Use `--agy` with a trusted absolute path to agy.exe if necessary. `--claude-model` and `--gemini-model` select available IDs in the corresponding families. Check the requested and reported model IDs. A favourable reply with a null `reported_model` becomes `UNVERIFIED` and cannot count towards approval. Check CLI compatibility before proceeding. Requesting the same model again will skip this unverified result.

| Status | Next action |
| --- | --- |
| `UNPROVEN` / `STALE` | Inspect the current inputs and run a fresh proof. |
| `DRAFT` | Check `awaiting`, `reviewers` and the live command's `skipped` list. A later authorised invocation can request only the outstanding reviews. |
| `FAIL` | Read the blocker. Correct the work, repeat local checks and review the revised version. Changing only the checker cannot clear a rejection. |
| `REVIEW_PASS` | Inspect both responses, evidence, model information and final rendering. Resolve any remaining concerns before delivery. |

Each reviewer gets its own request. The evaluator checks requirement coverage, supporting passages, a counterexample, images and recomputed values. Each distinct text deliverable or transcript in `delivery_copies` needs a `coverage` entry containing its exact file key, a 4–340 character quote and a specific observation. A quote from supporting evidence alone is insufficient. Each image needs an observation in `images`. A reviewer must not have helped prepare the work. An incorrect recomputation can also indicate a reviewer error. Investigate it. The CLI does not decide a dispute by majority vote. Read `blocking_receipts` for objections that still apply even after a new proof of the same candidate. A cooldown or attempt limit applies separately per family. At two received answers or three failed attempts for a version and proof, further requests to that family stop. Investigate the cause before revising. There are no automatic retries.

## 5. Deliver approved files locally

After inspecting and accepting both reviews, use a fresh folder name alongside the job. Never reuse an earlier delivery folder.

```powershell
python -B -I -S $entry release $job --to approved-v1 --confirm $version --accept-reviews
python -B -I -S $entry verify $job --to approved-v1
```

`MATCH` confirms the approved file set and byte hashes. Open the files in the target application as a final check. The commands do not upload, publish or submit anything.

For the main workflow, exit 0 means the command completed. Inspect its JSON status for the outcome. Exit 2 means a usage or validation error. Exit 3 signals `UNPROVEN`, `STALE`, `DRAFT` or `FAIL`. An edit warning exits 1.

## Optional offline reviewer exercises

Create a blinded pair or a synthetic calibration quiz. Choose new output paths. Keep the batch private. The commands never contact a service or generate approvals.

```powershell
python -B -I -S $entry judge pair before.txt after.txt rubric.txt --out pair.json
python -B -I -S $entry judge merge pair.json vote1.json vote2.json
python -B -I -S $entry judge quiz --out quiz.json
python -B -I -S $entry judge score quiz.json reply.json
```

For a pair, remove authorship cues and supply one packet from `packets` to each fresh reviewer. The order is reversed in the second packet. Each vote uses its exact packet `id` and one `choice` of `A`, `B`, `TIE` or `UNCHECKED`. For the quiz, give the single packet to a reviewer and collect its `id` and `answers` mapping every item ID to `OK`, `ERROR` or `UNCHECKED`. Review both error rates alongside coverage. These public exercises illustrate ordering effects and missed issues. They cannot qualify a reviewer for a particular field.
