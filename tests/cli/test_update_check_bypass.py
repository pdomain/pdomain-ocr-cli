"""Tests for the update-check bypass mechanism.

Covers the ``--no-auto-update-check`` flag and the ``PD_OCR_NO_UPDATE_CHECK``
env var, including the truthy-value matcher behind the env var.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from pdomain_ocr_cli import ocr_to_txt
from pdomain_ocr_cli.ocr_to_txt import _env_truthy, parse_args

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import SimpleNamespace


@pytest.mark.parametrize(
    "value",
    ["1", "true", "TRUE", "True", "yes", "Yes", "YES", "on", "ON"],
)
def test_env_truthy_accepts(value, monkeypatch):
    monkeypatch.setenv("PD_OCR_TEST_VAR", value)
    assert _env_truthy("PD_OCR_TEST_VAR") is True


@pytest.mark.parametrize(
    "value",
    ["0", "false", "False", "no", "NO", "off", "OFF", "", "garbage", "2", "y"],
)
def test_env_truthy_rejects(value, monkeypatch):
    monkeypatch.setenv("PD_OCR_TEST_VAR", value)
    assert _env_truthy("PD_OCR_TEST_VAR") is False


def test_env_truthy_unset(monkeypatch):
    monkeypatch.delenv("PD_OCR_TEST_VAR", raising=False)
    assert _env_truthy("PD_OCR_TEST_VAR") is False


def test_env_truthy_strips_whitespace(monkeypatch):
    monkeypatch.setenv("PD_OCR_TEST_VAR", "  1  \n")
    assert _env_truthy("PD_OCR_TEST_VAR") is True


def test_no_update_check_flag_default_false():
    with patch("sys.argv", ["pdomain-ocr", "page.png"]):
        args = parse_args()
    assert args.no_update_check is False


def test_no_auto_update_check_flag_set() -> None:
    with patch("sys.argv", ["pdomain-ocr", "--no-auto-update-check", "page.png"]):
        args = parse_args()
    assert args.no_update_check is True


def test_main_env_var_disables_update_check(mock_heavy_deps, monkeypatch, run_main, single_image):
    mock_heavy_deps()
    img, out = single_image
    monkeypatch.setenv("PD_OCR_NO_UPDATE_CHECK", "1")
    calls: list[bool] = []

    def record_disabled(disabled):
        calls.append(disabled)

    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", record_disabled)

    run_main("--layout-backend", "none", "-o", str(out), str(img))

    assert calls == [True]


def test_main_flag_bypasses_enabled_update_check_for_this_run(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
) -> None:
    mock_heavy_deps()
    img, out = single_image
    monkeypatch.delenv("PD_OCR_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setenv("PD_OCR_AUTO_UPDATE_CHECK", "1")
    calls: list[bool] = []

    def record_disabled(*, disabled: bool) -> None:
        calls.append(disabled)

    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", record_disabled)
    args = ("--layout-backend", "none", "-o", str(out), str(img))

    run_main("--no-auto-update-check", *args)
    run_main(*args)

    assert calls == [True, False]
