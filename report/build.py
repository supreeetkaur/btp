"""Build the report: fill {{placeholders}} in report.md from data/derived/results.json, then make HTML and PDF.

Placeholders look like {{replay.held_out.v4.clear.share|pct}}: a dotted path into results.json, then an
optional format (pct = percentage with one decimal, ci = "lo–hi%" from a two-number list, int, raw).
A missing path stops the build, so the report can never show a number the pipeline did not produce.
Output: report/build/report.html and report/build/report.pdf (Chrome or Chromium in headless mode).
Run: uv run python report/build.py
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / "build"
CHROME = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium", "chromium-browser"]


def lookup(data, path: str):
    for part in path.split("."):
        if isinstance(data, list):
            data = data[int(part)]
        elif part in data:
            data = data[part]
        else:
            raise KeyError(path)
    return data


def render(value, fmt: str) -> str:
    if fmt == "pct":
        return f"{100 * value:.1f}%"
    if fmt == "pct0":
        return f"{100 * value:.0f}%"
    if fmt == "ci":
        return f"{100 * value[0]:.1f}–{100 * value[1]:.1f}%"
    if fmt == "int":
        return f"{int(value):,}"
    if fmt == "k":
        return f"{value / 1000:.0f}k"
    if fmt == "p":
        return "< 0.001" if value < 0.001 else f"{value:.3f}"
    return str(value)


def fill(text: str, results: dict) -> str:
    def one(match):
        path, _, fmt = match.group(1).strip().partition("|")
        return render(lookup(results, path), fmt)
    return re.sub(r"\{\{(.+?)\}\}", one, text)


CSS = """
@page { size: A4; margin: 20mm 18mm 20mm 18mm; }
body { font-family: Georgia, 'Times New Roman', serif; font-size: 10.5pt; line-height: 1.45; color: #191919; }
h1 { font-family: Helvetica, Arial, sans-serif; font-size: 20pt; margin: 0 0 4pt; }
h2 { font-family: Helvetica, Arial, sans-serif; font-size: 13.5pt; margin: 18pt 0 6pt; border-bottom: 1px solid #ddd; padding-bottom: 2pt; }
h3 { font-family: Helvetica, Arial, sans-serif; font-size: 11pt; margin: 12pt 0 4pt; }
h1, h2, h3 { page-break-after: avoid; break-after: avoid; }
p, li { text-align: justify; hyphens: auto; }
table { border-collapse: collapse; margin: 8pt 0; font-size: 9pt; width: 100%; page-break-inside: avoid; }
th, td { border-bottom: 1px solid #e0e0e0; padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background: #f4f7fb; font-family: Helvetica, Arial, sans-serif; }
code { font-family: Menlo, Consolas, monospace; font-size: 8.6pt; background: #f5f5f5; padding: 0 2pt; }
pre { background: #f5f5f5; padding: 6pt; font-size: 8.3pt; overflow-x: hidden; white-space: pre-wrap; }
img { max-width: 100%; display: block; margin: 8pt auto 2pt; page-break-inside: avoid; }
.caption, figcaption { font-size: 8.8pt; color: #555; text-align: center; margin-bottom: 10pt; }
.meta { color: #555; font-size: 9.5pt; margin-bottom: 12pt; }
blockquote { border-left: 3px solid #257de0; margin: 8pt 0; padding: 2pt 10pt; color: #333; background: #f7faff; }
"""


def main() -> None:
    results = json.loads((ROOT / "data" / "derived" / "results.json").read_text())
    source = (HERE / "report.md").read_text()
    filled = fill(source, results)
    body = markdown.markdown(filled, extensions=["tables", "fenced_code", "toc", "attr_list"])
    BUILD.mkdir(exist_ok=True)
    if (BUILD / "figures").exists():
        shutil.rmtree(BUILD / "figures")
    shutil.copytree(HERE / "figures", BUILD / "figures")
    html = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Reversibility-First Oversight for LLM Coding Agents: Effect-Based Action Review, Verified Snapshot Rollback and Container Isolation over the Model Context Protocol</title><style>{CSS}</style></head><body>{body}</body></html>")
    (BUILD / "report.html").write_text(html)
    (BUILD / "report.md").write_text(filled)
    chrome = next((c for c in CHROME if shutil.which(c) or Path(c).exists()), None)
    if chrome is None:
        sys.exit("HTML written; no Chrome/Chromium found for the PDF.")
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={BUILD / 'report.pdf'}", (BUILD / "report.html").as_uri()],
                   check=True, capture_output=True, timeout=120)
    print("report ->", BUILD / "report.pdf")


if __name__ == "__main__":
    main()
