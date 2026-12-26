import html
import re

from markupsafe import Markup

INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
ITALIC_RE = re.compile(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$")
UNORDERED_RE = re.compile(r"^[-*]\s+(.+)$")
ORDERED_RE = re.compile(r"^\d+\.\s+(.+)$")


def _format_inline(escaped_text: str) -> str:
    """Apply safe inline Markdown formatting to already HTML-escaped text."""
    code_tokens: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        code_tokens.append(f'<code class="md-code">{match.group(1)}</code>')
        return f"\x00CODE{len(code_tokens) - 1}\x00"

    text = INLINE_CODE_RE.sub(_stash_code, escaped_text)
    text = BOLD_RE.sub(r"<strong>\1</strong>", text)
    text = ITALIC_RE.sub(r"<em>\1</em>", text)

    for idx, snippet in enumerate(code_tokens):
        text = text.replace(f"\x00CODE{idx}\x00", snippet)
    return text


def render_safe_markdown(raw: str) -> Markup:
    """Escape HTML first, then convert common Markdown blocks into clean semantic HTML."""
    escaped = html.escape(raw.replace("\r\n", "\n").replace("\r", "\n"), quote=True)
    lines = escaped.split("\n")

    blocks: list[str] = []
    paragraph: list[str] = []
    list_tag: str | None = None
    list_items: list[str] = []
    in_code_block = False
    code_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            body = "<br>".join(_format_inline(line) for line in paragraph)
            blocks.append(f"<p>{body}</p>")
            paragraph.clear()

    def flush_list() -> None:
        nonlocal list_tag
        if list_tag and list_items:
            items_html = "".join(f"<li>{_format_inline(item)}</li>" for item in list_items)
            blocks.append(f"<{list_tag}>{items_html}</{list_tag}>")
        list_tag = None
        list_items.clear()

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            flush_list()
            if in_code_block:
                code_body = "\n".join(code_lines)
                blocks.append(f'<pre class="md-pre"><code>{code_body}</code></pre>')
                code_lines.clear()
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(line)
            continue

        if not stripped:
            flush_paragraph()
            flush_list()
            continue

        heading_match = HEADING_RE.match(stripped)
        if heading_match:
            flush_paragraph()
            flush_list()
            blocks.append(f"<h4>{_format_inline(heading_match.group(1))}</h4>")
            continue

        ul_match = UNORDERED_RE.match(stripped)
        if ul_match:
            flush_paragraph()
            if list_tag not in (None, "ul"):
                flush_list()
            list_tag = "ul"
            list_items.append(ul_match.group(1))
            continue

        ol_match = ORDERED_RE.match(stripped)
        if ol_match:
            flush_paragraph()
            if list_tag not in (None, "ol"):
                flush_list()
            list_tag = "ol"
            list_items.append(ol_match.group(1))
            continue

        flush_list()
        paragraph.append(stripped)

    if in_code_block and code_lines:
        code_body = "\n".join(code_lines)
        blocks.append(f'<pre class="md-pre"><code>{code_body}</code></pre>')
    flush_paragraph()
    flush_list()

    return Markup("\n".join(blocks))
