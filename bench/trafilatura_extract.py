#!/usr/bin/env python3
"""trafilatura bench row: fetch_url then extract() as markdown. Prints markdown to stdout."""
import sys
import warnings

warnings.filterwarnings("ignore")

import trafilatura

if len(sys.argv) != 2:
    sys.exit("usage: trafilatura_extract.py <url>")

downloaded = trafilatura.fetch_url(sys.argv[1])
if not downloaded:
    sys.exit("fetch_url returned no data")
markdown = trafilatura.extract(
    downloaded, output_format="markdown", include_links=True, include_comments=False
)
if not markdown:
    sys.exit("extract returned no content")
sys.stdout.write(markdown)
