# Origins and credits

Codex Review Team is an independent community project. The v0.3.0 Beta 1 source was prepared with Codex assistance. Its public packaging, command line, installation scripts, offline example and tests were developed for this distribution. The evidence, editing and reviewer checks adapt the contributors' earlier local workflow. Personal configuration, private project files, previous reviews and account data are excluded from the release.

The following projects and articles informed design choices.

| Reference | Idea used here |
| --- | --- |
| [OpenAI Symphony specification](https://github.com/openai/symphony/blob/main/SPEC.md) | Give one coordinator responsibility for the state and outcome of work. |
| [peer-consult](https://github.com/arjunthilak05/peer-consult) | Ask an independent reviewer a bounded question with selected evidence. |
| [FastChat judge utilities](https://github.com/lm-sys/FastChat/blob/main/fastchat/llm_judge/common.py) | Repeat a pairwise comparison with the presentation order reversed. |
| [PaperRefine](https://github.com/wp-a/paper-refine) | Check that editing preserves the author's claims and evidence. |
| [Evaluating skills](https://developers.openai.com/blog/eval-skills) | Combine reproducible checks with human judgement. |

The [MIT licence](../LICENSE) covers the project source. The references above are design influences. Their repositories, plugins and services are not bundled. The offline CLI uses the Python standard library. Windows and PowerShell are supplied separately. For a source checkout, install Python with Tk yourself. The desktop launcher uses Python's Tk bindings. The optional skill and live routing use an independently installed Codex client. See [model routing](routing.md) for the public interfaces and local policy choices. External review needs a separate official Antigravity CLI installation, user account and eligible models.

The Windows x64 asset also contains the complete official [Python 3.14.11 Windows runtime](https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip). Its files are redistributed unchanged under their original terms. Use or redistribute the bundled Windows runtime only if you agree to its applicable terms, including the [restrictions on Microsoft components](https://github.com/python/cpython/blob/v3.14.11/PC/crtlicense.txt) in `support/python/LICENSE.txt`. The Microsoft components are for Windows. Retain the notices and pass the terms on to anyone receiving a copy. The packager adds readable copies of the two embedded Tcl/Tk notices as `support/python/tcl-license.terms` and `support/python/tk-license.terms`. The original DLLs are unchanged. [Tcl/Tk licensing terms](https://www.tcl-lang.org/software/tcltk/license.html). See also the [Python licence](https://docs.python.org/3.14/license.html) and the [build instructions](build.md).

The optional GitHub Actions workflow references checkout and setup-python. These actions run on the CI host and are not distributed in the archive. Third-party software, accounts, models and services remain subject to their own terms. Product names identify integrations only.
