"""A Markdown document as a printable PDF (the research brief). It only lays the text out: nothing is added or left out.
The text holds words from web pages, so raw HTML and pictures in it are not honoured and nothing is ever fetched."""
from __future__ import annotations

import html
import logging
from pathlib import Path

from markdown_it import MarkdownIt
from weasyprint import CSS, HTML
from weasyprint.text.fonts import FontConfiguration
from weasyprint.urls import URLFetcher, URLFetcherResponse

FONTS = Path(__file__).resolve().parent.parent / "fonts"
_md = MarkdownIt("commonmark", {"html": False, "linkify": True, "breaks": True}).enable(["table", "linkify"]).disable("image")
_md.linkify.set({"fuzzy_email": False, "fuzzy_link": False})      # only real web addresses become links, not "Levels.fyi"
logging.getLogger("weasyprint.progress").setLevel(logging.WARNING)

STYLE = """
@font-face { font-family: Geologica; src: url(file:regular); font-weight: 400; }
@font-face { font-family: Geologica; src: url(file:bold); font-weight: 700; }
@page { size: A4; margin: 18mm 16mm 18mm;
  @bottom-left { content: string(doc); font: 8pt Geologica, sans-serif; color: #5c6066; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 8pt Geologica, sans-serif; color: #5c6066; } }
html { font: 9.5pt/1.5 Geologica, "DejaVu Sans", "Lohit Devanagari", sans-serif; color: #16181b; }
body { margin: 0; overflow-wrap: anywhere; }
h1 { font-size: 19pt; line-height: 1.2; margin: 0 0 8pt; string-set: doc content(); }
h2 { font-size: 13pt; line-height: 1.25; margin: 20pt 0 6pt; padding-top: 8pt; border-top: 0.75pt solid #c9ccd1; }
h3 { font-size: 10.5pt; margin: 10pt 0 3pt; }
h1, h2, h3 { break-after: avoid; }
p, ul, ol { margin: 0 0 6pt; orphans: 2; widows: 2; } ul, ol { padding-left: 14pt; } li { margin: 0 0 2pt; } li > ul { margin: 2pt 0 0; }
a { color: #1f4fa8; text-decoration: none; }
em { font-style: normal; color: #5c6066; }
code { font: 7.8pt "DejaVu Sans Mono", monospace; }
pre { background: #f3f4f6; padding: 6pt 8pt; margin: 0; white-space: pre-wrap; }
table { width: 100%; border-collapse: collapse; margin: 4pt 0 10pt; font-size: 8pt; line-height: 1.4; table-layout: fixed; }
thead { display: table-header-group; }
th { text-align: left; border-bottom: 1pt solid #16181b; padding: 3pt 8pt 3pt 0; }
td { vertical-align: top; border-bottom: 0.5pt solid #d9dbdf; padding: 3.5pt 8pt 3.5pt 0; }
td code { font-size: 6.8pt; } tr { break-inside: avoid; }
th:first-child:nth-last-child(4) { width: 21%; } th:nth-child(2):nth-last-child(3) { width: 34%; } th:nth-child(4) { width: 12%; }
"""


class _OnlyFonts(URLFetcher):
    def fetch(self, url, headers=None):
        name = {"file:regular": "Geologica-Regular.ttf", "file:bold": "Geologica-Bold.ttf"}.get(url)
        if not name:
            raise ValueError("Nothing is fetched for a PDF")
        return URLFetcherResponse(url, (FONTS / name).read_bytes(), {"Content-Type": "font/ttf"})


def from_markdown(text: str, title: str) -> bytes:
    fonts, fetcher = FontConfiguration(), _OnlyFonts()
    page = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title></head><body>{_md.render(text)}</body></html>'
    return HTML(string=page, url_fetcher=fetcher).write_pdf(
        stylesheets=[CSS(string=STYLE, font_config=fonts, url_fetcher=fetcher)], font_config=fonts)
