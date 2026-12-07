"""Run the mirror pytest with an explicitly created, empty temporary directory.

The caller owns the directory and is responsible for cleanup after the run.
"""

import argparse
from pathlib import Path

import pytest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("temporary_root", type=Path)
    root = parser.parse_args().temporary_root.resolve(strict=True)
    if not root.is_dir() or any(root.iterdir()):
        parser.error("temporary_root must be an existing empty directory")

    class StorageRoot:
        @pytest.fixture
        def tmp_path(self) -> Path:
            return root

    return int(
        pytest.main(
            [
                "tests/unit/test_ai_storage_mirror.py",
                "--noconftest",
                "-p",
                "no:cacheprovider",
                "-o",
                "addopts=",
                "-q",
            ],
            plugins=[StorageRoot()],
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
