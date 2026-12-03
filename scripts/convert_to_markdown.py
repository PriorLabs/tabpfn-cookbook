#!/usr/bin/env python3
"""Convert notebooks into Mintlify-ready markdown files.

Author blocks and Colab buttons are injected automatically from frontmatter.
Embedded plot outputs are written to ``visuals/<slug>/`` and inserted into the
MDX as conversion walks the notebook.

Static images in markdown cells are normalized so they render everywhere,
including Colab, which ignores cell attachments and cannot resolve relative
paths. Images embedded as cell attachments (``![alt](attachment:name.png)``)
are written to ``visuals/<slug>/name.png``, and both attachment references and
relative ``../visuals/<slug>/...`` references are rewritten in the notebook to
the raw GitHub URL of that file. The notebook is written back when any
reference changed. If a code cell has both an embedded plot and a following
markdown cell pointing at a ``visuals/<slug>/`` image, the file named by that
markdown cell is refreshed and the markdown cell supplies the MDX image.

For markdown-only recipes, use ``process_markdown.py`` instead.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cookbook_utils import (
    COOKBOOKS_RAW_BASE_URL,
    cell_source,
    discover_slug_paths,
    ensure_colab_url,
    extract_cell_output,
    process_markdown_content,
    render_output_block,
    transform_markdown_for_mintlify,
    try_split_frontmatter,
    visual_raw_url,
)

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS_DIR = ROOT / "notebooks"
MARKDOWNS_DIR = ROOT / "markdowns"
VISUALS_DIR = ROOT / "visuals"

IMAGE_MIME_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

# Matches both the relative form (``../visuals/<slug>/x.png``) and the raw
# GitHub URL form the notebooks are normalized to.
VISUAL_MARKDOWN_REF_RE = re.compile(
    r"!\[([^\]]*)\]\((?:\.\./visuals/|"
    + re.escape(f"{COOKBOOKS_RAW_BASE_URL}/visuals/")
    + r")([^)]+)\)"
)

RELATIVE_VISUAL_REF_RE = re.compile(r"\]\(\.\./visuals/([^)]+)\)")

ATTACHMENT_REF_RE = re.compile(r"\]\(attachment:([^)]+)\)")
COLAB_TITLE_LINE = re.compile(r"^[ \t]*#[ \t]*@title\b.*(?:\n|$)", re.MULTILINE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all",
        action="store_true",
        help="Convert every notebook in notebooks/.",
    )
    parser.add_argument(
        "--slug",
        help="Convert a single notebook by slug (filename without .ipynb).",
    )
    return parser.parse_args()


def extract_image_outputs(outputs: list[dict] | None) -> list[tuple[bytes, str]]:
    images: list[tuple[bytes, str]] = []
    for output in outputs or []:
        data = output.get("data") or {}
        for mime, extension in IMAGE_MIME_EXTENSIONS.items():
            if mime not in data:
                continue
            payload = data[mime]
            if isinstance(payload, list):
                payload = "".join(payload)
            images.append((base64.b64decode(payload), extension))
            break
    return images


def parse_visual_markdown_ref(source: str, slug: str) -> tuple[str, str] | None:
    match = VISUAL_MARKDOWN_REF_RE.search(source)
    if not match:
        return None
    alt, path = match.group(1), match.group(2).strip()
    if not path.startswith(f"{slug}/"):
        return None
    return Path(path).name, alt


def following_visual_ref(cells: list[dict], cell_index: int, slug: str) -> tuple[str, str] | None:
    next_index = cell_index + 1
    if next_index >= len(cells):
        return None
    next_cell = cells[next_index]
    if next_cell.get("cell_type") != "markdown":
        return None
    return parse_visual_markdown_ref(cell_source(next_cell), slug)


def preceding_heading_alt(cells: list[dict], cell_index: int) -> str | None:
    for index in range(cell_index - 1, -1, -1):
        cell = cells[index]
        if cell.get("cell_type") != "markdown":
            continue
        for line in cell_source(cell).splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                return stripped.lstrip("#").strip()
    return None


def write_visual(slug: str, filename: str, image_bytes: bytes) -> Path:
    output_dir = VISUALS_DIR / slug
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / filename
    path.write_bytes(image_bytes)
    return path


def next_auto_filename(plot_index: int, extension: str) -> str:
    """Stable per-run name; overwrites the same slot so convert stays idempotent."""
    return f"plot-{plot_index:02d}{extension}"


def emit_plot_images(
    *,
    cells: list[dict],
    cell_index: int,
    slug: str,
    plot_counter: list[int],
) -> list[str]:
    """Write embedded plot outputs and return MDX image markdown blocks to insert.

    Returns an empty list when a following markdown cell already references
    ``../visuals/<slug>/...`` (that cell will emit the image). Embedded bytes
    still refresh that named file when present.
    """
    cell = cells[cell_index]
    images = extract_image_outputs(cell.get("outputs"))
    if not images:
        return []

    manual = following_visual_ref(cells, cell_index, slug)
    blocks: list[str] = []

    for image_offset, (image_bytes, extension) in enumerate(images):
        if manual is not None and image_offset == 0:
            filename, _alt = manual
            if not filename.endswith(extension):
                filename = f"{Path(filename).stem}{extension}"
            write_visual(slug, filename, image_bytes)
            continue

        plot_counter[0] += 1
        filename = next_auto_filename(plot_counter[0], extension)
        alt = preceding_heading_alt(cells, cell_index) or f"Plot {plot_counter[0]}"
        write_visual(slug, filename, image_bytes)
        blocks.append(
            transform_markdown_for_mintlify(
                f"![{alt}](../visuals/{slug}/{filename})"
            )
        )

    return blocks


def write_attachments(attachments: dict, slug: str) -> None:
    """Write markdown cell attachments to ``visuals/<slug>/``."""
    for name, data in attachments.items():
        if "image/svg+xml" in data:
            payload = data["image/svg+xml"]
            if isinstance(payload, list):
                payload = "".join(payload)
            # SVG MIME payloads are XML text, unlike base64-encoded raster images.
            write_visual(slug, name, payload.encode("utf-8"))
            continue
        for mime in IMAGE_MIME_EXTENSIONS:
            if mime in data:
                payload = data[mime]
                if isinstance(payload, list):
                    payload = "".join(payload)
                write_visual(slug, name, base64.b64decode(payload))
                break


def normalize_markdown_cell_images(cell: dict, slug: str) -> bool:
    """Rewrite a markdown cell's static images to raw GitHub URLs, in place.

    Attachments are extracted to ``visuals/<slug>/`` and dropped from the cell.
    Both ``attachment:name`` and ``../visuals/<slug>/name`` references become
    ``https://raw.githubusercontent.com/.../visuals/<slug>/name`` so they render
    in Colab as well as Jupyter and GitHub. Returns True if the cell changed.
    """
    text = cell_source(cell)
    attachments = cell.get("attachments") or {}

    if attachments:
        write_attachments(attachments, slug)

    def replace_attachment(match: re.Match[str]) -> str:
        name = match.group(1).strip()
        if name not in attachments:
            return match.group(0)
        return f"]({visual_raw_url(f'{slug}/{name}')})"

    def replace_relative(match: re.Match[str]) -> str:
        return f"]({visual_raw_url(match.group(1).strip())})"

    new_text = ATTACHMENT_REF_RE.sub(replace_attachment, text)
    new_text = RELATIVE_VISUAL_REF_RE.sub(replace_relative, new_text)

    changed = new_text != text or bool(attachments)
    if new_text != text:
        cell["source"] = new_text.splitlines(keepends=True)
    if "attachments" in cell:
        del cell["attachments"]
    return changed


def normalize_notebook_images(notebook: dict, slug: str) -> bool:
    """Normalize static images in every markdown cell. Returns True if anything changed."""
    changed = False
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") == "markdown":
            changed |= normalize_markdown_cell_images(cell, slug)
    return changed


def notebook_needs_image_normalization(notebook: dict) -> bool:
    """True when a markdown cell still uses attachments or relative visuals paths."""
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") != "markdown":
            continue
        if cell.get("attachments"):
            return True
        text = cell_source(cell)
        if ATTACHMENT_REF_RE.search(text) or RELATIVE_VISUAL_REF_RE.search(text):
            return True
    return False


def notebook_to_mdx(notebook: dict, *, slug: str) -> str:
    body_parts: list[str] = []
    frontmatter: str | None = None
    frontmatter_consumed = False
    cells = notebook.get("cells", [])
    plot_counter = [0]

    for cell_index, cell in enumerate(cells):
        cell_type = cell.get("cell_type")

        if cell_type == "markdown":
            text = cell_source(cell).strip()
            if not text:
                continue

            if not frontmatter_consumed:
                extracted, remainder = try_split_frontmatter(text)
                if extracted:
                    frontmatter = extracted
                    frontmatter_consumed = True
                    if remainder.strip():
                        body_parts.append(transform_markdown_for_mintlify(remainder.strip()))
                    continue

            body_parts.append(transform_markdown_for_mintlify(text))
            continue

        if cell_type == "code":
            # Colab form titles ("# @title ...") only matter in Colab; drop them from the docs.
            code = COLAB_TITLE_LINE.sub("", cell_source(cell)).strip("\n")
            if code:
                body_parts.append(f"```python\n{code}\n```")
                output_text = extract_cell_output(cell)
                if output_text:
                    body_parts.append(render_output_block(output_text))
                body_parts.extend(
                    emit_plot_images(
                        cells=cells,
                        cell_index=cell_index,
                        slug=slug,
                        plot_counter=plot_counter,
                    )
                )

    if not frontmatter:
        raise ValueError("missing frontmatter in first markdown cell")

    body = "\n\n".join(body_parts).rstrip()
    if body:
        return f"{frontmatter}\n{body}\n"
    return f"{frontmatter}\n"


def load_notebook(notebook_path: Path) -> dict:
    return json.loads(notebook_path.read_text(encoding="utf-8"))


def write_notebook(notebook_path: Path, notebook: dict) -> None:
    # Same layout nbformat uses, so the diff is limited to the changed cells.
    notebook_path.write_text(
        json.dumps(notebook, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def convert_notebook_to_mdx(notebook_path: Path) -> str:
    """Return the MDX for a notebook without touching the notebook file.

    Image references are normalized in memory first, so the result matches what
    ``convert_notebook`` produces once the notebook has been rewritten.
    """
    notebook = load_notebook(notebook_path)
    slug = notebook_path.stem
    normalize_notebook_images(notebook, slug)
    return ensure_colab_url(notebook_to_mdx(notebook, slug=slug), slug)


def convert_notebook(notebook_path: Path) -> tuple[Path, bool]:
    """Convert a notebook to MDX. Returns the MDX path and whether the notebook was rewritten."""
    notebook = load_notebook(notebook_path)
    slug = notebook_path.stem
    notebook_rewritten = normalize_notebook_images(notebook, slug)
    if notebook_rewritten:
        write_notebook(notebook_path, notebook)

    mdx = process_markdown_content(ensure_colab_url(notebook_to_mdx(notebook, slug=slug), slug))
    output_path = MARKDOWNS_DIR / f"{slug}.mdx"
    output_path.write_text(mdx, encoding="utf-8")
    return output_path, notebook_rewritten


def main() -> int:
    args = parse_args()
    if not args.all and not args.slug:
        print("Pass --all or --slug <name>", file=sys.stderr)
        return 1

    MARKDOWNS_DIR.mkdir(parents=True, exist_ok=True)

    try:
        notebooks = discover_slug_paths(
            NOTEBOOKS_DIR, extension=".ipynb", slug=args.slug, label="notebook"
        )
    except FileNotFoundError as error:
        print(error, file=sys.stderr)
        return 1

    errors = 0
    for notebook_path in notebooks:
        try:
            output_path, notebook_rewritten = convert_notebook(notebook_path)
            if notebook_rewritten:
                print(
                    f"Rewrote {notebook_path.relative_to(ROOT)} "
                    "(static image references now point at raw GitHub URLs)"
                )
            print(f"Wrote {output_path.relative_to(ROOT)}")
        except ValueError as error:
            print(f"  - {notebook_path.name}: {error}", file=sys.stderr)
            errors += 1

    if errors:
        return 1

    print(f"Converted {len(notebooks) - errors} notebook(s) to {MARKDOWNS_DIR.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
