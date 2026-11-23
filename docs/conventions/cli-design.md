---
Status: active
Owner: CT
Created: 2026-11-23
Last verified: 2026-11-23
Kind: process
---

# CLI design

Make commands easy to discover at a terminal and predictable in scripts.
Use these conventions when designing or reviewing any command-line interface.
The recommendations draw on the [Command Line Interface Guidelines](https://clig.dev/).

## Agent Index

- **Kind:** process
- **Status:** active
- **Read when:** designing or reviewing a command-line interface.
- **Search terms:** CLI design, positional arguments, flags, subcommands,
  mutual exclusion, help, stderr, exit status, configuration precedence.

## Give inputs and operations clear names

- Use positional arguments for obvious inputs, such as a list of files that all
  play the same role. Name inputs with different roles. OCR takes images or
  directories as positionals and names the destination with `--output-dir`.
  [Arguments and flags](https://clig.dev/#arguments-and-flags)
- Use flags to adjust an operation. Use subcommands for distinct jobs with
  their own inputs or help. In OCR, `--save-json` adds a JSON file alongside
  the text, while `update` manages the installation. Keep shared flag names
  consistent across subcommands.
  [Arguments and flags](https://clig.dev/#arguments-and-flags) · [Subcommands](https://clig.dev/#subcommands)
- Give every flag a descriptive long name. Save single-letter aliases for
  frequent uses with familiar meanings. OCR offers `-o` for `--output-dir`
  and `-r` for `--recursive`. Show long names in scripts.
  [Arguments and flags](https://clig.dev/#arguments-and-flags)
- Use one option with named values for a single setting, such as
  `--layout-backend` in OCR. If flags select incompatible actions, reject
  the combination before doing work and name the conflict.
  `pdomain-ocr update --check --yes` reports the conflicting flags on stderr
  and exits with status 2. OCR also rejects combining
  `--local-layout-dir` with `--hf-layout-repo`.
  [Arguments and flags](https://clig.dev/#arguments-and-flags) · [Errors](https://clig.dev/#errors)

## Make help and errors actionable

Give `-h` and `--help` at the top level and on subcommands. Put common
examples near the top, and show defaults and constraints with the options.
If a command requires arguments, show brief usage when they are missing.
`pdomain-ocr --help` groups options by task, and `pdomain-ocr update --help`
shows the update modes. For bad input, name the problem and give the next step.
[Help](https://clig.dev/#help) · [Errors](https://clig.dev/#errors)

## Keep pipelines and scripts reliable

Put results on stdout and diagnostics on stderr when writing to standard streams.
Return zero for success and nonzero for failure. Document which failures have
distinct statuses and what partial success means.
[The Basics](https://clig.dev/#the-basics)

**Proposal.** If OCR adds single-image streaming, consider accepting `-`
as the input path to read image data from stdin. A tool with one output
file can use the same convention to send its contents to stdout.
[Arguments and flags](https://clig.dev/#arguments-and-flags)

Give automation a path that never prompts. Fail with instructions when
required input is missing and stdin is redirected. If scripts parse output,
offer stable plain text or a documented format such as JSON. Keep terminal
effects out of redirected output, and give scripts time to migrate when
a documented interface changes.
[Output](https://clig.dev/#output) · [Interactivity](https://clig.dev/#interactivity) · [Future-proofing](https://clig.dev/#future-proofing)

## Explain which settings win

Use flags for one run, environment variables for session overrides, and
project files for settings the team shares. When a setting has multiple
sources, document their priority. Start with flags, then the process
environment, project config, user config, system config, and built-in
defaults. In OCR, `--no-auto-update-check` and `PD_OCR_NO_UPDATE_CHECK=1` each
disable automatic checks even when the user preference enables them.
[Configuration](https://clig.dev/#configuration) · [Environment variables](https://clig.dev/#environment-variables)
