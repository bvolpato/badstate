"""The pages as one HTML file, with the data, the program, and the fonts inside."""

import base64
import json
import re
from pathlib import Path
from typing import Any

STATIC = Path(__file__).with_name("static")
# Each font is about 250 kB in this file, so it has only the ones that the pages use most.
FONTS = re.compile(
    r"cmu-(?:serif-500-roman|concrete-500-(?:roman|italic)|concrete-700-roman|typewriter-text-500-roman)-"
)
KINDS = {"svg": "image/svg+xml", "woff2": "font/woff2"}


def data_uri(name: str) -> str:
    kind = KINDS[name.rsplit(".", 1)[-1]]
    content = base64.b64encode((STATIC / "assets" / name).read_bytes()).decode()
    return f"data:{kind};base64,{content}"


def style(text: str) -> str:
    def face(match: re.Match) -> str:
        name = re.search(r"url\(\./([^)]+\.woff2)\)", match[0])
        if not name or not FONTS.match(name[1]):
            return ""
        source = f'src:url({data_uri(name[1])})format("woff2")'
        return re.sub(r"src:[^;}]*", lambda _: source, match[0])

    return re.sub(r"@font-face\s*\{[^}]*\}", face, text)


def program(text: str) -> str:
    text = re.sub(
        r"new URL\([`\"']([^`\"']+\.svg)[`\"'],\s*import\.meta\.url\)\.href",
        lambda match: json.dumps(data_uri(match[1].rsplit("/", 1)[-1])),
        text,
    )
    return text.replace("</script", "<\\/script")


def build(data: dict[str, Any]) -> str:
    """`data` maps the paths that the pages load to their content."""
    html = (STATIC / "index.html").read_text()
    sheet = re.search(r'<link rel="stylesheet"[^>]*assets/([^"]+\.css)"[^>]*>', html)
    script = re.search(r'<script type="module"[^>]*assets/([^"]+\.js)"[^>]*></script>', html)
    if not sheet or not script:
        raise RuntimeError("the pages are not built: run `pnpm -C web build`")
    css = style((STATIC / "assets" / sheet[1]).read_text())
    js = program((STATIC / "assets" / script[1]).read_text())
    # Text of a source can have `</script>` or `<!--`, which would end or hide the rest of the page.
    held = json.dumps(data).replace("<", "\\u003c")
    html = re.sub(r'\s*<link rel="icon"[^>]*>', "", html)
    html = html.replace(sheet[0], f"<style>{css}</style>")
    return html.replace(
        script[0],
        f'<script>window.__BADSTATE__ = {held}</script>\n<script type="module">{js}</script>',
    )
