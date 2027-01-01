"""Unit tests for the batched OCR processing work-count budget."""

from __future__ import annotations

from tests.perf.batch_processing_work import measure


def test_batch_processing_work_counts_default_budget() -> None:
    counts = measure(page_count=12, batch_pages=4)
    assert counts == {
        "batch.ocr_batches": 3,
        "batch.pages_processed": 12,
        "decode.calls": 12,
        "decode.header_probes": 12,
        "decode.imdecode_calls": 12,
        "stale.dir_scans": 1,
    }


def test_batch_processing_work_counts_track_batch_size_changes() -> None:
    counts = measure(page_count=12, batch_pages=2)
    assert counts == {
        "batch.ocr_batches": 6,
        "batch.pages_processed": 12,
        "decode.calls": 12,
        "decode.header_probes": 12,
        "decode.imdecode_calls": 12,
        "stale.dir_scans": 1,
    }
