"""Dòng lệnh sinh manifest: ``uv run python -m screening_matching.repro.cli``."""

from __future__ import annotations

import argparse
import logging
import sys

from screening_matching.console import setup_cli_logging
from screening_matching.repro.manifest import manifest_hash, write_manifest
from screening_matching.repro.run_context import assemble_manifest, load_run_context

LOGGER = logging.getLogger(__name__)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Đọc tham số dòng lệnh.

    Args:
        argv: Tham số (không gồm tên chương trình).

    Returns:
        Namespace chứa ``profile``, ``model`` và ``skip_verify``.
    """
    parser = argparse.ArgumentParser(description="Sinh configs/manifest.json (SPEC §4I).")
    parser.add_argument("--profile", default="audit", help="chế độ chạy trong runtime.toml")
    parser.add_argument("--model", required=True, help="id model trong models.toml")
    parser.add_argument(
        "--skip-verify", action="store_true", help="không băm lại file model (nhanh hơn)"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Sinh manifest và ghi ra ``configs/manifest.json``.

    Args:
        argv: Tham số dòng lệnh; mặc định lấy từ ``sys.argv``.

    Returns:
        Mã thoát ``0``.
    """
    setup_cli_logging()
    args = parse_args(sys.argv[1:] if argv is None else argv)
    ctx = load_run_context()
    profile = ctx.runtime.profile(args.profile)
    manifest, _ = assemble_manifest(ctx, profile, args.model, verify_model=not args.skip_verify)
    target = ctx.repo.configs / "manifest.json"
    write_manifest(target, manifest)
    LOGGER.info("đã ghi %s (manifest_hash=%s)", target, manifest_hash(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
