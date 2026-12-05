"""Configure the local Studio target without probing it or submitting work."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--runtime", type=Path, default=ROOT / ".local/runtime.json")
    parser.add_argument(
        "--enable-execution",
        action="store_true",
        help="Explicitly enable later user-confirmed local execution; submits nothing now",
    )
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "src"))
    from visual_platform.services.studio_local_config import configure

    if not args.profile.is_file() or args.profile.stat().st_size > 100_000:
        parser.error("a bounded profile JSON file is required")
    try:
        result = configure(
            args.runtime,
            args.profile.read_text(encoding="utf-8-sig"),
            args.url,
            root=ROOT,
            enable=args.enable_execution,
        )
    except (ValueError, OSError, UnicodeError):
        # Do not print parsing exceptions that may contain private input.
        parser.exit(
            2,
            "Configuration refused; check profile, private runtime and lock; nothing submitted.\n",
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
