"""Print a README install line with its two values filled in, as a friend would paste it.

    python3 .github/scripts/readme_line.py sh|powershell ARCHIVE_URL ARCHIVE_SHA256
"""
import re
import sys
from pathlib import Path

language, url, digest = sys.argv[1:4]
readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
section = readme[readme.index("## On a Mac" if language == "sh" else "## On Windows"):]
line = re.search(rf"```{language}\n(.+?)\n```", section, re.S).group(1)
print(line.replace("ARCHIVE_URL", url).replace("ARCHIVE_SHA256", digest))
