#!/usr/bin/env python3
"""Headless notebook test runner shared across PriorLabs repositories.

Each notebook executes inside its own ephemeral ``uv run --no-project``
environment constructed from the ``pip install`` lines inside the notebook
itself. Pip-only cells are skipped during execution so packages are installed
once cleanly via ``uv``.

Two dependency resolution modes are supported:
- ``sandbox`` (default): installs packages exactly as specified in the notebook
  (matching what a Colab/PyPI user gets).
- ``override-local``: strips specs matching ``--override-package`` (e.g.
  ``tabpfn``) and installs ``--local-path`` (default ``.``) instead, so library
  PRs test notebooks against the checkout under test.

``google.colab.userdata`` is shimmed via ``colab_shim/`` so notebooks calling
``userdata.get("TABPFN_TOKEN")`` resolve to environment variables automatically.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

RUNNER_DIR = Path(__file__).resolve().parent
COLAB_SHIM_DIR = RUNNER_DIR / "colab_shim"
EXECUTOR = RUNNER_DIR / "_execute_notebook.py"

EXECUTOR_PACKAGES = ("nbclient>=0.10", "nbformat>=5.10", "ipykernel>=6.29", "ipywidgets>=8")

PIP_INSTALL_RE = re.compile(r"pip3?\s+install\s+(.*)$")
PIP_FLAGS_WITH_VALUE = {
    "-i",
    "--index-url",
    "--extra-index-url",
    "-f",
    "--find-links",
    "-r",
    "--requirement",
}


def cell_source(cell: dict) -> str:
    source = cell.get("source", "")
    if isinstance(source, list):
        return "".join(source)
    return source


def is_command_cell(source: str) -> bool:
    """True when every non-comment code line is a shell (``!``) or magic (``%``) command."""
    code_lines = [
        line.strip()
        for line in source.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not code_lines:
        return False
    return all(line.startswith(("!", "%")) for line in code_lines)


def normalize_pkg_name(spec: str) -> str:
    return re.split(r"[\[<>=!~;@ ]", spec, maxsplit=1)[0].lower().replace("_", "-")


def pip_requirements(notebook_path: Path) -> list[str]:
    """Extract package specs from every ``pip install`` line in the notebook, in order."""
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    specs: list[str] = []
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        for line in cell_source(cell).splitlines():
            match = PIP_INSTALL_RE.search(line.strip())
            if not match:
                continue
            try:
                tokens = shlex.split(match.group(1))
            except ValueError:
                tokens = match.group(1).split()
            skip_next = False
            for token in tokens:
                if skip_next:
                    skip_next = False
                    continue
                if token in PIP_FLAGS_WITH_VALUE:
                    skip_next = True
                    continue
                if token.startswith("-"):
                    continue
                if token not in specs:
                    specs.append(token)
    return specs


def pip_only_cell_indices(notebook_path: Path) -> list[int]:
    """Return indices of code cells that only run ``!``/``%`` pip install commands."""
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    indices: list[int] = []
    for index, cell in enumerate(notebook.get("cells", [])):
        if cell.get("cell_type") != "code":
            continue
        source = cell_source(cell)
        if is_command_cell(source) and "pip install" in source:
            indices.append(index)
    return indices


def notebook_requires_tabpfn_token(notebook_path: Path) -> bool:
    """Heuristic: True if the notebook installs tabpfn-client or references TABPFN_TOKEN."""
    text = notebook_path.read_text(encoding="utf-8")
    if "TABPFN_TOKEN" in text or "tabpfn_client" in text:
        return True
    return any(normalize_pkg_name(spec) == "tabpfn-client" for spec in pip_requirements(notebook_path))


def parse_skip_set(raw_skips: list[str]) -> set[str]:
    skips: set[str] = set()
    for entry in raw_skips:
        for item in re.split(r"[,\s]+", entry.strip()):
            if item:
                skips.add(item)
                if item.endswith(".ipynb"):
                    skips.add(Path(item).stem)
    return skips


def is_skipped(notebook_path: Path, repo_root: Path, skips: set[str]) -> bool:
    rel = notebook_path.relative_to(repo_root).as_posix()
    return (
        notebook_path.stem in skips
        or notebook_path.name in skips
        or rel in skips
    )


def discover_notebooks(args: argparse.Namespace, repo_root: Path) -> list[Path]:
    if args.notebooks:
        raw_items = [
            item
            for entry in args.notebooks
            for item in re.split(r"[,\n]+", entry.strip())
            if item.strip()
        ]
        paths = []
        for item in raw_items:
            p = Path(item.strip())
            if not p.is_absolute():
                p = repo_root / p
            if p.exists() and p.suffix == ".ipynb":
                paths.append(p.resolve())
            else:
                print(f"Warning: notebook path not found or not .ipynb, ignoring: {item}", file=sys.stderr)
        return sorted(set(paths))

    return sorted(p.resolve() for p in repo_root.glob(args.glob) if p.is_file())


def build_command(notebook_path: Path, args: argparse.Namespace, repo_root: Path) -> list[str]:
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    command = [
        "uv",
        "run",
        "--no-project",
        "--refresh",
        "--exclude-newer",
        now,
        "--python",
        args.python,
    ]

    specs = pip_requirements(notebook_path)
    override_norm = (
        normalize_pkg_name(args.override_package) if args.override_package else None
    )

    if args.install_mode == "override-local" and override_norm:
        filtered = [s for s in specs if normalize_pkg_name(s) != override_norm]
        local_path = Path(args.local_path)
        if not local_path.is_absolute():
            local_path = (repo_root / local_path).resolve()
        specs = [str(local_path), *filtered]

    for spec in [*specs, *args.extra_with, *EXECUTOR_PACKAGES]:
        command += ["--with", spec]

    command += ["python", str(EXECUTOR), str(notebook_path), "--timeout", str(args.timeout)]
    for index in pip_only_cell_indices(notebook_path):
        command += ["--skip-cell", str(index)]
    if args.failed_dir:
        failed_copy = Path(args.failed_dir) / f"{notebook_path.stem}.failed.ipynb"
        command += ["--failed-copy", str(failed_copy)]
    if args.in_place:
        command += ["--in-place"]
    return command


def kernel_environment() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(COLAB_SHIM_DIR), env.get("PYTHONPATH", "")) if part
    )
    env.setdefault("TABPFN_NO_BROWSER", "1")
    env.setdefault("MPLBACKEND", "Agg")
    return env


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Root directory of the caller repo.")
    parser.add_argument("--glob", default="notebooks/**/*.ipynb", help="Glob pattern relative to --repo-root.")
    parser.add_argument(
        "--notebooks",
        action="append",
        default=[],
        help="Explicit notebook paths (repeatable or comma/newline-separated). Overrides --glob.",
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        help="Notebook stems, filenames, or relative paths to skip (repeatable or comma/space-separated).",
    )
    parser.add_argument(
        "--install-mode",
        choices=("sandbox", "override-local"),
        default="sandbox",
        help="Install mode for notebook dependencies.",
    )
    parser.add_argument(
        "--override-package",
        default="",
        help="Package name to replace with --local-path when --install-mode=override-local.",
    )
    parser.add_argument(
        "--local-path",
        default=".",
        help="Local package path used when --install-mode=override-local.",
    )
    parser.add_argument("--python", default="3.12", help="Python version for ephemeral uv environments.")
    parser.add_argument("--timeout", type=int, default=900, help="Per-cell timeout in seconds.")
    parser.add_argument("--with", dest="extra_with", action="append", default=[], help="Extra package spec (repeatable).")
    parser.add_argument("--failed-dir", type=Path, default=Path(".notebook-failures"), help="Directory for failed copies.")
    parser.add_argument(
        "--skip-missing-secrets",
        action="store_true",
        help="Skip notebooks requiring TABPFN_TOKEN when it is not set (e.g. external fork PRs).",
    )
    parser.add_argument("--in-place", action="store_true", help="Overwrite notebooks in place on success.")
    parser.add_argument("--keep-going", action="store_true", help="Run all notebooks even if one fails.")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = args.repo_root.resolve()

    if not args.dry_run and shutil.which("uv") is None:
        print("uv is required: https://docs.astral.sh/uv/", file=sys.stderr)
        return 1

    skips = parse_skip_set(args.skip)
    candidates = discover_notebooks(args, repo_root)

    if not candidates:
        print("No notebooks matched; nothing to run.")
        return 0

    passed: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for notebook_path in candidates:
        rel = notebook_path.relative_to(repo_root).as_posix()
        if is_skipped(notebook_path, repo_root, skips):
            print(f"SKIPPED {rel} (configured in skip list)")
            skipped.append(rel)
            continue

        if (
            args.skip_missing_secrets
            and not os.environ.get("TABPFN_TOKEN")
            and notebook_requires_tabpfn_token(notebook_path)
        ):
            print(f"SKIPPED {rel} (requires TABPFN_TOKEN, not available in environment)")
            skipped.append(rel)
            continue

        command = build_command(notebook_path, args, repo_root)
        print(f"\n=== {rel}")
        print("    " + " ".join(shlex.quote(part) for part in command), flush=True)
        if args.dry_run:
            passed.append(rel)
            continue

        started = time.monotonic()
        result = subprocess.run(command, cwd=notebook_path.parent, env=kernel_environment(), check=False)
        elapsed = time.monotonic() - started
        if result.returncode != 0:
            msg = f"FAILED {rel} - exited with code {result.returncode} after {elapsed:.0f}s"
            print(msg, flush=True)
            failed.append(rel)
            if not args.keep_going:
                break
        else:
            print(f"PASSED {rel} ({elapsed:.0f}s)", flush=True)
            passed.append(rel)

    print(
        f"\nSummary: {len(passed)} passed, {len(skipped)} skipped, {len(failed)} failed.",
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
