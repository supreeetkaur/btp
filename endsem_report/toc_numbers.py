"""Reads the built PDF and writes the page number of every heading to toc_pages.json."""
import json, re, subprocess
from pathlib import Path
HERE = Path(__file__).parent
src = (HERE / "build_report.py").read_text()
toc = eval(re.search(r"TOC = (\[.*?\n\])", src, re.S).group(1))
pdf = str(HERE / "BTP_EndSem_Report.pdf")
n = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout).group(1))
pages = [subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), "-layout", pdf, "-"], capture_output=True, text=True).stdout
         for i in range(1, n + 1)]
start = next(i for i, t in enumerate(pages) if re.search(r"^\s*Abstract\s*$", t, re.M) and "TABLE OF CONTENTS" not in t)
res = {}
for lvl, name in toc:
    pat = name.upper() if (lvl == 0 and name[0].isdigit()) else name
    for i in range(start, n):
        if re.search(r"^\s*" + re.escape(pat) + r"\s*$", pages[i], re.M):
            res[name] = i - start + 1
            break
    else:
        print("heading not found:", name)
(HERE / "toc_pages.json").write_text(json.dumps(res, indent=1))
