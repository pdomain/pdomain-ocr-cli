"""Execute planned OCR batches and report page progress."""

from __future__ import annotations

import sys
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pdomain_ocr_cli._ocr._artifacts import find_stale_outputs
from pdomain_ocr_cli._ocr._page_processing import process_page
from pdomain_ocr_cli._ocr._pipeline import clear_layout_debug_env, setup_layout_debug_env
from pdomain_ocr_cli._ocr._runtime import BatchRuntimeError
from pdomain_ocr_cli._startup_notices import env_truthy

if TYPE_CHECKING:
    from pathlib import Path

    from pdomain_ocr_cli._cli_args import CliArgs
    from pdomain_ocr_cli._ocr._batch_plan import BatchPlan, PageJob
    from pdomain_ocr_cli._ocr._page_processing import (
        ImageEncoder,
        LayoutDetector,
        OcrPage,
        ValidateWordPreservation,
    )
    from pdomain_ocr_cli._ocr._policy import RunPolicy
    from pdomain_ocr_cli._ocr._runtime import RuntimeSession


@dataclass(frozen=True)
class BatchRunResult:
    """Page totals for the launcher's final status."""

    processed: int
    errors: int
    interrupted: bool


def _format_error_detail(exc: BaseException) -> str:
    """Include each affected path when commit and rollback both fail."""
    if isinstance(exc, BaseExceptionGroup):
        details = "; ".join(str(sub) for sub in exc.exceptions)
        return f"{exc.message}: {details}"
    return str(exc)


def _record_error(img_path: Path, exc: BaseException) -> None:
    print()  # noqa: T201  # Close the unfinished CLI progress line.
    print(  # noqa: T201  # CLI output
        f"ERROR processing {img_path}: {_format_error_detail(exc)}", file=sys.stderr
    )
    if env_truthy("PD_OCR_DEBUG"):
        import traceback

        traceback.print_exc(file=sys.stderr)


def run_batch_plan(
    batch_plan: BatchPlan,
    *,
    args: CliArgs,
    policy: RunPolicy,
    runtime_session: RuntimeSession[OcrPage],
    layout_detector: LayoutDetector | None,
    illustration_deps: tuple[ImageEncoder, set[object]] | None,
    validate_word_preservation: ValidateWordPreservation | None,
) -> BatchRunResult:
    """Run planned jobs in order, stopping if page processing is interrupted."""
    errors = 0
    processed = 0

    # Load the imaging stack only when an OCR run reaches batch processing.
    from pdomain_ocr_cli._ocr._image_decode import decode_image

    jobs = batch_plan.jobs
    pending = deque(jobs)
    batch_number = 0
    # Scan once, before this run stages anything that could be mistaken for a leftover.
    stale_outputs = find_stale_outputs(job.dest_dir for job in jobs)
    while pending:
        batch_number += 1

        # Decode separately so a corrupt file cannot abort the OCR batch.
        survivor_jobs: list[PageJob] = []
        survivor_arrays: list[object] = []
        survivor_ids: list[str] = []
        survivor_pixels = 0
        slots = batch_plan.chunk_size
        while pending and slots:
            job = pending.popleft()
            slots -= 1
            img_path = job.image_path
            try:
                decoded = decode_image(img_path, survivor_pixels)
            except Exception as e:  # noqa: BLE001  # per-image decode error: catch all, report, continue
                # Successful decodes print progress later, when their pages are written.
                print(f"Processing {img_path} ...", end=" ", flush=True)  # noqa: T201  # CLI output
                _record_error(img_path, e)
                errors += 1
                continue
            if decoded is None:
                pending.appendleft(job)
                break
            survivor_jobs.append(job)
            survivor_arrays.append(decoded.array)
            survivor_ids.append(img_path.name)
            survivor_pixels += decoded.pixels

        if not survivor_arrays:
            continue

        try:
            chunk_pages = runtime_session.run_batch(
                survivor_arrays,
                source_identifiers=survivor_ids,
            )
        except BatchRuntimeError as exc:
            print(  # noqa: T201  # CLI output
                f"ERROR processing batch {batch_number}: {exc}",
                file=sys.stderr,
            )
            errors += len(survivor_jobs)
            continue
        for job, page, source_arr in zip(survivor_jobs, chunk_pages, survivor_arrays, strict=True):
            img_path = job.image_path
            print(f"Processing {img_path} ...", end=" ", flush=True)  # noqa: T201  # CLI output
            try:
                # Directory creation and debug setup failures belong to this page.
                job.dest_dir.mkdir(parents=True, exist_ok=True)
                debug_file = (
                    setup_layout_debug_env(args, job.dest_dir, img_path.stem)
                    if policy.layout_debug_announced
                    else None
                )
                if page is None:
                    print()  # noqa: T201  # Close the unfinished CLI progress line.
                    print(f"WARNING: no pages in result for {img_path}", file=sys.stderr)  # noqa: T201  # CLI output
                    errors += 1
                    continue

                extra_paths = process_page(
                    job,
                    page,
                    source_arr,
                    args=args,
                    policy=policy,
                    layout_detector=layout_detector,
                    validate_word_preservation=validate_word_preservation,
                    illustration_deps=illustration_deps,
                    debug_file=debug_file,
                    stale_outputs=stale_outputs,
                )

                out_path = job.txt_path
                tag = " (no-reorg)" if args.no_reorg else ""
                if extra_paths:
                    print(f"-> {out_path}, {', '.join(extra_paths)}{tag}")  # noqa: T201  # CLI output
                else:
                    print(f"-> {out_path}{tag}")  # noqa: T201  # CLI output
                processed += 1
            except KeyboardInterrupt as exc:
                print()  # noqa: T201  # Close the unfinished CLI progress line.
                # The transaction attaches rollback failures with add_note().
                try:
                    interrupt_notes = exc.__notes__
                except AttributeError:
                    interrupt_notes = []
                for note in interrupt_notes:
                    print(note, file=sys.stderr)  # noqa: T201  # CLI output
                return BatchRunResult(processed=processed, errors=errors, interrupted=True)
            except Exception as e:  # noqa: BLE001  # per-image error: catch all, report, continue batch
                _record_error(img_path, e)
                errors += 1
            finally:
                clear_layout_debug_env()

    return BatchRunResult(processed=processed, errors=errors, interrupted=False)
