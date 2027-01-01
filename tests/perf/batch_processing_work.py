"""Deterministic work-count budget for batched OCR planning and page processing."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from pdomain_ocr_cli import _cli_args, ocr_to_txt
from pdomain_ocr_cli._ocr import _batch_plan, _batch_run, _image_decode, _policy, _runtime


class _BudgetPage:
    """Minimal OcrPage collaborator for exercising the production batch pipeline."""

    def __init__(self, text: str) -> None:
        self.text: str | None = text
        self.words: list[object] = []
        self.diagnostic_pure_ocr: object = None
        self.diagnostic_post_noise_removal: object = None
        self.reorganized: bool = False

    def reorganize_page(
        self,
        *,
        layout: object = None,
        drop_layout_words: bool = False,
        emit_illustration_placeholders: bool = True,
    ) -> None:
        _ = (layout, drop_layout_words, emit_illustration_placeholders)
        self.reorganized = True


def _write_fixture_images(input_dir: Path, count: int) -> list[Path]:
    paths: list[Path] = []
    for idx in range(count):
        path = input_dir / f"page_{idx:03d}.png"
        image = Image.new("RGB", (64, 48), color=(255, 255, 255))
        image.save(path, format="PNG")
        paths.append(path)
    return paths


def measure(*, page_count: int = 12, batch_pages: int = 4) -> dict[str, int]:
    """Run the production batch pipeline on temp PNGs and return work counts."""
    counts: Counter[str] = Counter()

    with tempfile.TemporaryDirectory(prefix="pdomain-ocr-perf-") as tmp_str:
        root = Path(tmp_str)
        input_dir = root / "input"
        output_dir = root / "output"
        input_dir.mkdir()
        output_dir.mkdir()

        images = _write_fixture_images(input_dir, page_count)
        argv = [
            "pdomain-ocr",
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--batch-pages",
            str(batch_pages),
            "-o",
            str(output_dir),
            str(input_dir),
        ]
        with patch.object(sys, "argv", argv):
            raw_args = _cli_args.parse_args()
        args = _cli_args.coerce_cli_args(raw_args)
        policy = _policy.build_run_policy(args)
        batch_plan = _batch_plan.build_batch_plan(
            inputs=args.inputs,
            recursive=args.recursive,
            output_dir=output_dir,
            is_image_file=ocr_to_txt._IS_IMAGE_FILE,
            batch_pages=args.batch_pages,
        )

        def runner(
            decoded_images: list[object],
            *,
            predictor: object,
            device: str,
            source_identifiers: list[str],
        ) -> list[_BudgetPage]:
            _ = (predictor, device)
            counts["batch.ocr_batches"] += 1
            return [
                _BudgetPage(f"OCR text for {name}")
                for _img, name in zip(decoded_images, source_identifiers, strict=True)
            ]

        session = _runtime.DefaultRuntimeSession(
            predictor=object(),
            device="cpu",
            runner=runner,
        )

        real_find_stale = _batch_run.find_stale_outputs
        real_iterdir = Path.iterdir
        real_decode_image = _image_decode.decode_image
        real_image_open = _image_decode.Image.open
        real_imdecode = _image_decode.cv2.imdecode

        def counting_iterdir(path_self: Path):
            counts["stale.dir_scans"] += 1
            return real_iterdir(path_self)

        def counting_find_stale(directories):
            with patch.object(Path, "iterdir", counting_iterdir):
                return real_find_stale(directories)

        def counting_decode_image(path: Path, chunk_pixels: int):
            counts["decode.calls"] += 1
            return real_decode_image(path, chunk_pixels)

        def counting_image_open(fp, *open_args, **open_kwargs):
            counts["decode.header_probes"] += 1
            return real_image_open(fp, *open_args, **open_kwargs)

        def counting_imdecode(buf, flags):
            counts["decode.imdecode_calls"] += 1
            return real_imdecode(buf, flags)

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(_batch_run, "find_stale_outputs", side_effect=counting_find_stale)
            )
            stack.enter_context(
                patch.object(_image_decode, "decode_image", side_effect=counting_decode_image)
            )
            stack.enter_context(
                patch.object(_image_decode.Image, "open", side_effect=counting_image_open)
            )
            stack.enter_context(
                patch.object(_image_decode.cv2, "imdecode", side_effect=counting_imdecode)
            )
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            result = _batch_run.run_batch_plan(
                batch_plan,
                args=args,
                policy=policy,
                runtime_session=session,
                layout_detector=None,
                illustration_deps=None,
                validate_word_preservation=None,
            )

        assert result.errors == 0
        assert not result.interrupted
        assert result.processed == page_count
        counts["batch.pages_processed"] = result.processed

        for image_path in images:
            txt_path = output_dir / f"{image_path.stem}.txt"
            assert txt_path.read_text(encoding="utf-8") == f"OCR text for {image_path.name}"

    expected_keys = (
        "batch.ocr_batches",
        "batch.pages_processed",
        "decode.calls",
        "decode.header_probes",
        "decode.imdecode_calls",
        "stale.dir_scans",
    )
    for key in expected_keys:
        assert counts[key] > 0, f"counter {key!r} observed no real work"
    return {key: counts[key] for key in expected_keys}


if __name__ == "__main__":
    print(json.dumps(measure()))
