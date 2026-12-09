#!/bin/sh
# Rebuild figures, Word file and PDF. Run from the repository root. Builds twice so the
# table of contents gets the right page numbers.
set -e
uv run --locked python endsem_report/make_figures.py
for pass in 1 2; do
  python3 endsem_report/build_report.py
  (cd endsem_report && soffice --headless --convert-to pdf BTP_EndSem_Report.docx >/dev/null 2>&1)
  [ $pass = 1 ] && python3 endsem_report/toc_numbers.py
done
pdfinfo endsem_report/BTP_EndSem_Report.pdf | grep Pages
