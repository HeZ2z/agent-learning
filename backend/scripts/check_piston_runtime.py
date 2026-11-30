"""Deployment gate for the configured Piston runtime."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable

from app.core.config import settings
from app.services.judge_health import PistonHealthChecker


def main(
        argv: list[str] | None = None,
        checker_factory: Callable[..., PistonHealthChecker] = PistonHealthChecker,
) -> int:
    """Check that Piston exposes the configured judge runtime."""
    args = _parse_args(argv)
    checker = checker_factory(
        base_url=args.base_url,
        timeout_seconds=args.timeout_seconds,
        language_version=args.runtime_version,
        language=args.language,
    )
    result = checker.check()
    print(json.dumps(result.to_response_body(), ensure_ascii=False, indent=2))
    return 0 if result.status == "healthy" else 1


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fail unless Piston exposes the configured judge runtime.",
    )
    parser.add_argument(
        "--base-url",
        default=settings.piston_base_url,
        help="Piston base URL. Defaults to PISTON_BASE_URL/settings.",
    )
    parser.add_argument(
        "--runtime-version",
        default=settings.piston_python_version,
        help="Required Piston runtime version. Defaults to PISTON_PYTHON_VERSION/settings.",
    )
    parser.add_argument(
        "--language",
        default="python",
        help="Required Piston runtime language. Defaults to python.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=settings.piston_timeout_seconds,
        help="Piston HTTP timeout in seconds. Defaults to PISTON_TIMEOUT_SECONDS/settings.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
