---
Status: active
Owner: CT
Created: 2026-05-19
Last verified: 2026-11-15
Kind: usage
---

# Full usage options

Use this guide to choose OCR options, prepare model files, and manage updates.
See the [install guide](../../README.md#install) to get started.
Run `pdomain-ocr --help` for the options available in your installed version.
Use the full spelling of long options.

## Inputs and outputs

```sh
# Single image — output written alongside as page.txt
pdomain-ocr page.png

# Multiple images (any mix of files / directories)
pdomain-ocr page1.png page2.png images/

# All images in a directory (non-recursive)
pdomain-ocr images/

# Recurse into subdirectories
pdomain-ocr --recursive images/

# Write outputs into a specific directory.
# When inputs include directories, structure is mirrored under -o.
pdomain-ocr -o output/ page.png
pdomain-ocr -r images/ -o output/      # output/ mirrors images/'s tree

# Also save the OCR document as JSON next to the .txt
pdomain-ocr --save-json page.png
```

Supported file extensions include `.avif`, `.bmp`, `.gif`, `.heic`, `.heif`,
`.j2k`, `.jp2`, `.jpeg`, `.jpf`, `.jpg`, `.jpx`, `.pbm`, `.pgm`, `.png`,
`.pnm`, `.ppm`, `.tif`, `.tiff`, and `.webp`. Extensions are case-insensitive.
The CLI also recognizes image headers. It warns when an explicit file
argument is not an image and skips non-images when scanning a directory.

Prefix a directory name with `./` if it matches a maintenance command.
For example, `pdomain-ocr ./download-models` processes that directory.

### See where a single image and a folder write their text

Pass `--output-dir` to choose where the CLI writes the text files.
These commands use paths relative to the current directory.

```sh
pdomain-ocr "input.png" --output-dir "out-single"
pdomain-ocr "ten-pages/" --output-dir "out-folder"
```

The first command writes `out-single/input.txt`. The second writes one
`.txt` file per image in `out-folder/`.

The screenshots replay a verified macOS run. The absolute paths belong
to that test. The text versions show the same commands and filenames.

![Terminal showing a single input image and its output path](assets/ocr-single-file.png)

[Single-image terminal text](assets/ocr-single-file.txt)

![Terminal showing an input folder and its ten output files](assets/ocr-folder.png)

[Ten-image folder terminal text](assets/ocr-folder.txt)

### Image resource limits

Images over 100 MiB or 100 million pixels fail with a message naming the
file and limit. OCR continues with the other images. Large pages can make
batches smaller than `--batch-pages` requests. These limits are fixed, and
there is no per-image timeout. See [how the CLI limits image sizes and batches](../architecture/cli-orchestration.md#execution-invariants).

## Text normalization

```sh
# Curly quotes become straight quotes.
pdomain-ocr --straight-quotes page.png

# Em dash → ASCII double hyphen (— → --)
pdomain-ocr --em-dash-to-double-hyphen page.png
```

`--straight-quotes` covers the eight common curly variants
(`‘-‟`). Prime symbols (`′`, `″`) are intentionally left
alone — they're meaningful in measurements and citations.

### Future proposal: output normalization (not implemented)

ASCII output normalization is deferred. See the [roadmap](../roadmap.md),
[design](../specs/2026-07-21-normalize-output-design.md), and
[deferred issue](../issues/2026-07-19-normalize-output-flag-deferred.md).

## Model selection

The installer caches the default models. OCR fetches missing files when
needed. The default OCR revision is the commit behind `v0.7` in
`pdomain/pdomain-ocr-models` on Hugging Face. Use `--hf-revision` to select a
different revision. When you choose another repository, also choose a
revision from that repository. Otherwise the CLI still requests the
default commit.

```sh
# Select a commit from the default repo
pdomain-ocr --hf-revision 8b7f9b31d55015d16febaa99ae1d42960904028c page.png

# For a different repository, give its repository ID and revision
pdomain-ocr --hf-repo myorg/my-ocr-models --hf-revision main page.png

# Override the filenames within the repo
pdomain-ocr --hf-detection-file detection/custom.pt \
       --hf-recognition-file recognition/custom.pt page.png

# Use local .pt files instead of downloading.
# Both flags must be provided together.
pdomain-ocr --local-detection-file ./detection.pt \
       --local-recognition-file ./recognition.pt page.png

# OCR pages in smaller chunks (must be >= 1; default 4)
pdomain-ocr --batch-pages 2 page1.png page2.png page3.png
```

Local `.pt` files are loaded as-is. If sibling `.arch` / `.vocab`
files exist next to them, they're picked up automatically.

### Model trust boundary

Use custom OCR weights and layout checkpoints only from sources you trust.
The CLI warns about unpinned model revisions and custom checkpoint sources.
See [model sources and trust checks](../architecture/cli-orchestration.md#trust-and-network-boundaries).

## Layout detection

Layout detection helps place captions, marginal notes, and page numbers in
reading order. `--no-reorganization` skips layout unless you request
`--extract-illustrations` for crops.
See [how layout-aware OCR works](../architecture/layout-aware-ocr.md).

To use custom PP-DocLayout weights, choose either a local directory or a
Hugging Face repository. Both options require the
`pp-doclayout-plus-l` backend, the default. The local directory must exist
and contain a PP-DocLayout checkpoint. A snapshot of the default layout
model includes `config.json`, `preprocessor_config.json`, and
`model.safetensors`. The loader reads the directory without contacting the
Hub for layout files. OCR weights still use the selected OCR model sources.

`--hf-layout-repo` fetches the latest weights and opts in to trusting the
remote checkpoint. The CLI rejects a Hub ID that also names an existing
local path.

```sh
# Skip layout detection entirely (faster, lower-quality reorg on
# pages with figures, captions, marginalia, etc.)
pdomain-ocr --layout-backend none page.png

# Switch to the rule-based contour heuristic
pdomain-ocr --layout-backend contour page.png

# Load local PP-DocLayout weights
pdomain-ocr --local-layout-dir ~/my-finetuned-layout/ page.png

# Load PP-DocLayout weights from a Hugging Face repository you trust
pdomain-ocr --hf-layout-repo owner/model page.png

# Tighten / loosen the confidence threshold (0..1, default 0.5).
# Values outside [0, 1] (and `nan` / `inf`) are rejected at parse time.
pdomain-ocr --layout-confidence 0.3 page.png

# Crop figure / decoration / table regions to i_<stem>_<n>.jpg
pdomain-ocr --extract-illustrations page.png

# Suppress empty figure / decoration / table placeholder blocks in the
# reorganized .txt (caption text is still preserved)
pdomain-ocr --no-illustration-placeholders page.png
```

`--extract-illustrations` requires an enabled layout backend. You can use
`contour` or `pp-doclayout-plus-l`.

## Reorganize controls

Reorganization puts OCR text in reading order. Use `--no-reorganization` to
keep the original OCR reading order in text and JSON. Use
`--validate-reorganization` to warn about missing words after reorganization.

```sh
pdomain-ocr --no-reorganization --save-json page.png
pdomain-ocr --validate-reorganization page.png
pdomain-ocr --save-json --save-reorganization-diagnostics page.png
pdomain-ocr --experimental-drop-figure-words page.png
pdomain-ocr --layout-debug page.png
pdomain-ocr --layout-debug --layout-debug-dir debug/ page.png
```

Use `--save-reorganization-diagnostics` with `--save-json` to save three
text and JSON pairs for each reorganized page.
The regular pair contains the final text and document. The `.pure-ocr` pair
shows raw OCR, and the `.post-noise` pair shows the text after noise removal
and before reorganization.

`--experimental-drop-figure-words` allows removal of OCR words
inside figures. The default keeps every word. This flag keeps footnotes, headers,
footers, and abandoned regions. See the [layout behavior and related flags](../architecture/layout-aware-ocr.md#related-flags).

### Always-on noise-drop warning

When figure-noise removal drops words, the CLI always prints the page name,
the count, and a sample of dropped words to stderr. Rerun with
`--save-json --save-reorganization-diagnostics` to compare the three snapshots.

## JSON Contract

Each `--save-json` sidecar contains one page in `pages`. It also includes
`source_lib`, `source_identifier` (the input filename), and `source_path`
(the path to the image used by the CLI).

## Misc

```sh
# Print the installed version
pdomain-ocr --version

# Skip the background GitHub-tag check (offline runs, locked-down
# networks, or just to silence the upgrade notice).
# Can also be set persistently: export PD_OCR_NO_UPDATE_CHECK=1
pdomain-ocr --no-auto-update-check page.png

# Built-in help — authoritative listing of every flag
pdomain-ocr --help
```

## Installer behavior

See the [install guide](../../README.md#install) for each platform. The
installer caches the default detection, recognition, and layout models.
Use the [skip flag](../../README.md#skip-model-downloads-during-installation)
to defer downloads. Run `pdomain-ocr download-models` to fill the cache later.

| Command | What it does |
| --- | --- |
| `pdomain-ocr download-models` | Cache the default OCR and layout models. |
| `pdomain-ocr update --check` | Compare the installed version with the latest stable release. |
| `pdomain-ocr update` | Ask before updating a `uv tool` installation. |
| `pdomain-ocr update --yes` | Update without asking. |
| `pdomain-ocr update --auto-check {on,off}` | Save your automatic update-check preference. |
| `pdomain-ocr uninstall` | Preview and confirm removal of a `uv tool` installation on macOS or Linux. |

The updater checks the approved version and loads the OCR runtime through
the installed launcher. If the check fails, the worker tries to restore the
previous installation. On Windows, exit code 0 acknowledges the handoff.
Wait for the worker to report an update, a rollback, or the need for recovery.

If the update stops before it reports a result, run the recovery command
printed before activation. It works even if the launcher cannot start. If
recovery reports a conflict, keep the journal and parked environment.

If an input named `update` is in the current directory, run the interactive
updater from another directory. Explicit update modes such as
`pdomain-ocr update --check` still work there. Use `./update` for the OCR input.

See [how installation and updates work](../architecture/installation-and-updates.md).

### Uninstall options

The `uninstall` command requires a `uv tool` installation on Linux or macOS.
Use `pdomain-ocr uninstall --preview` to see the paths and eligible cleanup
options. Run `pdomain-ocr uninstall` and type `REMOVE` to confirm. By default,
it keeps update settings, cached models, uv, and Python.

| Flag | Effect |
| --- | --- |
| `--preview` | Show paths and eligible cleanup without removing anything. |
| `--remove-settings` | Remove the CLI's saved update settings. |
| `--remove-models` | Remove eligible verified model files owned only by this CLI. |
| `--remove-uv` | Remove uv files that the installer can verify it owns. |
| `--remove-python` | Remove the eligible managed Python build. |

Cleanup can fail if ownership or eligibility cannot be verified. OCR inputs
and outputs stay in place. On Windows, open **Settings → Apps → Installed apps → OCR CLI** for a
native setup installation. The preview lists eligible paths and explains
why choices are unavailable. The uv group selects eligible uv executables,
managed Python, and the package cache. Clearing the cache requires separate
confirmation because other uv tools may rely on it. To clear the saved update
preference, select **Also remove OCR CLI settings**. Setup offers Visual C++
removal only when it can verify that OCR CLI installed the runtime and owns
it exclusively. Confirm that choice separately because other Windows apps
may need the runtime. For a terminal installation, use the PowerShell
installer's `-UninstallPreview` and `-Uninstall` options. Add `-RemoveUvCache`
to request cache clearing. See the
[uninstall guide](../../README.md#uninstall).

### Environment variables

| Variable | Effect |
| --- | --- |
| `PD_OCR_NO_UPDATE_CHECK=1` | Turn off automatic update checks. |
| `PD_OCR_AUTO_UPDATE_CHECK=1` or `0` | Override the saved background-check preference for this run. |
| `PD_OCR_INSTALL_AUTO_UPDATE_CHECK=1` or `0` | Save the background-check preference during installation. |
| `PD_OCR_NO_GPU_NUDGE=1` | Hide the [CUDA startup notice](../../README.md#faq). |
| `PD_OCR_INSTALL_PYTHON` | Choose the installer Python version. The default is `3.13`. |
| `PD_OCR_DEBUG=1` | Show a traceback for image errors and a message for failed automatic update checks. |
| `PD_OCR_REORGANIZE_STRICT=1` | Raise an error if reorganization drops words. By default, unexpected drops are restored with a warning. |
| `HF_HOME`, `HF_HUB_CACHE` | Change the model cache location. The default is `~/.cache/huggingface/hub`. |
| `HF_HUB_OFFLINE=1` | Use cached Hub files without contacting Hugging Face. The run fails if it needs missing files. |

Use `--layout-debug` and `--layout-debug-dir` to control layout reports.

### Conflicting flags / no-op combinations

The CLI rejects combining `--local-layout-dir` with `--hf-layout-repo`.
It also rejects either flag with a backend other than `pp-doclayout-plus-l`,
and `--extract-illustrations` with `--layout-backend none`.

The CLI warns and continues when an option has no effect.

| Option | When it has no effect |
| --- | --- |
| `--save-reorganization-diagnostics` | With `--no-reorganization` or without `--save-json`. |
| `--validate-reorganization`, `--experimental-drop-figure-words`, `--no-illustration-placeholders` | With `--no-reorganization`. |
| `--layout-debug` | With `--layout-backend none` or `--no-reorganization`. |
| `--layout-debug-dir` | When the layout debug report is disabled. |

## Automatic update checks

Automatic checks are off by default. The [install guide](../../README.md#install-with-automatic-update-checks)
shows both ways to turn them on during installation. The installer flag takes
precedence over the environment variable. With the flag omitted, set
`PD_OCR_INSTALL_AUTO_UPDATE_CHECK=0` to turn checks off. Leave both unset to
keep your saved preference.

Change your preference later with `pdomain-ocr update --auto-check on` or
`pdomain-ocr update --auto-check off`. You can also set `auto_check = true`
or `auto_check = false` in `update.toml`.

- Linux and macOS use `$XDG_CONFIG_HOME/pdomain-ocr/` or
  `~/.config/pdomain-ocr/` when `XDG_CONFIG_HOME` is unset.
- Windows uses `%APPDATA%\pdomain-ocr\`.

`PD_OCR_AUTO_UPDATE_CHECK=1` or `0` takes precedence over the saved setting.
Use `--no-auto-update-check` to turn off automatic checks for one run.
`PD_OCR_NO_UPDATE_CHECK=1` does the same for all runs that inherit it.
Either takes precedence over `PD_OCR_AUTO_UPDATE_CHECK` and the saved
setting. Run `pdomain-ocr update --check` to check on demand.

## Full flag table

Use full long option names. The CLI also accepts `-h`, `-r`, and `-o`.

### Input and output flags

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--recursive` | `-r` | off | Recurse into subdirectories of input dirs. |
| `--output-dir DIR` | `-o` | input's dir | Where `.txt` files, JSON files, and illustration crops are written. |
| `--save-json` | | off | Write the OCR document as `<stem>.json`. With `--no-reorganization`, the document contains raw OCR. |
| `--extract-illustrations` | | off | Crop figure, decoration, and table regions. Requires an enabled layout backend. |

### Text normalization flags

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--straight-quotes` | | off | Convert curly quotes to straight ASCII quotes. |
| `--em-dash-to-double-hyphen` | | off | Convert em dashes to `--`. |

### OCR models and batching

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--hf-repo REPO_ID` | | `pdomain/pdomain-ocr-models` | HF Hub repo for OCR models. |
| `--hf-revision REVISION` | | commit behind `v0.7` | Hugging Face revision in the repository selected by `--hf-repo`. |
| `--hf-detection-file PATH` | | `detection/pdomain-all-detection-model-finetuned.pt` | Detection-model path within the HF repo. |
| `--hf-recognition-file PATH` | | `recognition/pdomain-all-recognition-model-finetuned.pt` | Recognition-model path within the HF repo. |
| `--local-detection-file PT_FILE` | | — | Local detection `.pt` file. Supply both local model files. |
| `--local-recognition-file PT_FILE` | | — | Local recognition `.pt` file. Supply both local model files. |
| `--batch-pages N` | | `4` | Pages per OCR batch. Must be `>= 1`. |

### Page layout and reading order

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--layout-backend {none,contour,pp-doclayout-plus-l}` | | `pp-doclayout-plus-l` | Layout backend. |
| `--local-layout-dir DIR` | | — | Load custom PP-DocLayout weights offline from an existing directory. |
| `--hf-layout-repo REPO_ID` | | — | Load the latest PP-DocLayout weights from a Hugging Face repo and opt in to trusting its checkpoint. |
| `--layout-confidence THRESHOLD` | | `0.5` | Region-confidence threshold (0..1). |
| `--no-reorganization` | | off | Emit raw OCR and skip layout detection unless illustration extraction needs it. |
| `--no-illustration-placeholders` | | off | Suppress empty figure / decoration / table placeholder blocks in the reorganized output. Caption text is preserved. No effect with `--no-reorganization`. |

### Diagnostics and experiments

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--validate-reorganization` | | off | Warn if reorganization drops any OCR words. |
| `--save-reorganization-diagnostics` | | off | Save the raw OCR and post-noise snapshots as JSON and text. Requires `--save-json` and reorganization. |
| `--layout-debug` | | off | Write layout debug text. Requires reorganization and an enabled layout backend. |
| `--layout-debug-dir DIR` | | output dir | Choose where `--layout-debug` writes its reports. |
| `--experimental-drop-figure-words` | | off | Allow reorganization to remove OCR words inside figures. |

### General

| Flag | Aliases | Default | Purpose |
| --- | --- | --- | --- |
| `--help` | `-h` | — | Show help and exit. |
| `--version` | | — | Print version and exit. |
| `--no-auto-update-check` | | off | Turn off automatic update checks for this run. |
