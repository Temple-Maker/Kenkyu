"""Convert out/REPORT.md to out/REPORT.pdf (markdown -> HTML -> wkhtmltopdf).

    python3 report/build_pdf.py out/REPORT.md out/REPORT.pdf

Needs the `markdown` package and the `wkhtmltopdf` binary. Not part of the pipeline's
standard-library-only core; the Markdown file is the source of truth.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

CSS = """
@page { size: Letter; }
body { font-family: 'DejaVu Sans', Helvetica, Arial, sans-serif; font-size: 10.5pt; line-height: 1.45; color: #1b1f24; }
h1 { font-size: 21pt; margin: 0 0 4pt; color: #0f2a43; }
h2 { font-size: 14.5pt; margin: 22pt 0 6pt; padding-bottom: 3pt; border-bottom: 1.2pt solid #0f2a43; color: #0f2a43; page-break-after: avoid; }
h3 { font-size: 11.5pt; margin: 14pt 0 4pt; color: #0f2a43; page-break-after: avoid; }
p, li { margin: 4pt 0; }
a { color: #1a5fa8; text-decoration: none; word-break: break-all; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 8.3pt; table-layout: auto; }
th { background: #0f2a43; color: #fff; text-align: left; padding: 4pt 5pt; font-weight: 600; }
td { border-bottom: 0.6pt solid #cfd6de; padding: 3.5pt 5pt; vertical-align: top; word-wrap: break-word; overflow-wrap: anywhere; }
tr { page-break-inside: avoid; }
tr:nth-child(even) td { background: #f5f7fa; }
code { font-family: 'DejaVu Sans Mono', monospace; font-size: 8.6pt; background: #eef1f5; padding: 0 2pt; }
pre { background: #f3f5f8; border-left: 2.5pt solid #0f2a43; padding: 7pt 9pt; font-size: 8pt; line-height: 1.35; white-space: pre-wrap; word-wrap: break-word; page-break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 8pt; }
blockquote { margin: 8pt 0; padding: 6pt 12pt; background: #eef4fb; border-left: 3pt solid #1a5fa8; font-size: 11.5pt; }
"""


def main(src: str, dst: str) -> None:
    text = Path(src).read_text()
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    # Bare <https://...> autolinks: make them explicit so the converter keeps them clickable.
    text = re.sub(r"<(https?://[^>\s]+)>", r"[\1](\1)", text)
    html = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])
    page = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{html}</body></html>"
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(page)
    subprocess.run(
        ["wkhtmltopdf", "--quiet", "--page-size", "Letter", "--margin-top", "16mm", "--margin-bottom", "16mm",
         "--margin-left", "14mm", "--margin-right", "14mm", "--enable-local-file-access", f.name, dst],
        check=True)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
