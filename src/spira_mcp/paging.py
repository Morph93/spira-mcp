"""Deliver a tool result of any length in parts, so that no client cuts it.

MCP clients do not show a long result whole: Kiro moves anything from 30,000 characters
to a file and shows 500 + 500 of them, Claude Code does the same at its own limit. The
model then works from a preview. Here a long text is split into parts that stay below
those limits. There is no upper bound: a longer text only has more parts. The parts
joined together are the text, character for character, and the last line of every
result says whether it is complete.
"""

import hashlib
import re

# Per part, counted as the client counts it: in JSON form, in UTF-16 units. Kiro's limit
# (30,000) is the lowest known one; the rest is room for the marker lines.
PART_SIZE = 20_000

# Where a part may end, best first. A row, a list item or a paragraph is cut only when it
# is itself longer than half a part.
_CUTS = [re.compile(p, re.I) for p in (
    r"</table>", r"</tr>", r"</li>|</h[1-6]>", r"</p>|</div>|</td>|</th>|<br\s*/?>", r"\n", r">", r"\s")]
_TABLE_TAG = re.compile(r"<(/?)table\b[^>]*>", re.I)
_ROW = re.compile(r"<tr\b.*?</tr>", re.I | re.S)
_IMG = re.compile(r"<img\b", re.I)


def _cost(ch):
    if ch in '"\\\n\r\t\b\f':
        return 2
    code = ord(ch)
    if code < 0x20:
        return 6
    return 2 if code > 0xFFFF else 1


def split(text, size=PART_SIZE):
    """Split text into parts of at most `size`; "".join(parts) == text."""
    parts, start = [], 0
    while start < len(text):
        end, used = start, 0
        while end < len(text):
            cost = _cost(text[end])
            if used + cost > size and end > start:
                break
            used += cost
            end += 1
        if end < len(text):
            half = start + (end - start) // 2
            for cut in _CUTS:
                last = None
                for last in cut.finditer(text, half, end):
                    pass
                if last:
                    end = last.end()
                    break
        parts.append(text[start:end])
        start = end
    return parts or [""]


def _open_table_headers(text, position):
    """The first row of every table that is still open at `position`."""
    open_tables = []
    for tag in _TABLE_TAG.finditer(text, 0, position):
        if not tag.group(1):
            open_tables.append(tag.end())
        elif open_tables:
            open_tables.pop()
    rows = (_ROW.search(text, start, position) for start in open_tables)
    return [row.group() for row in rows if row and len(row.group()) <= PART_SIZE // 10]


def render(text, part=1, tool="the tool", size=PART_SIZE):
    """Part `part` of the text, between lines that say what it is and what is left to read."""
    parts = split(text, size)
    total = len(parts)
    if not 1 <= part <= total:
        return f"There is no part {part}: this result has {total} part(s). Call {tool} with part=1 to {total}."

    images = len(_IMG.findall(text))
    pictures = (f"\n[{images} image(s) in this text: only their <img> tags are shown. The number in each src "
                f"(/<product>/Attachment/<number>.aspx) is a document id: get_document saves the image to a file "
                f"to look at]") if images else ""
    if total == 1:
        return f"{text}\n[COMPLETE: the whole result, in 1 part]{pictures}"

    version = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    counts = (f"{len(text):,} characters, {len(re.findall(r'<table', text, re.I))} table(s), "
              f"{len(re.findall(r'<tr', text, re.I))} table row(s), {images} image(s)")
    head = f"[PART {part} of {total} | version {version} | the whole: {counts}]\n"
    before = sum(len(p) for p in parts[:part - 1])
    for row in _open_table_headers(text, before):
        head += f"[this part starts inside a table whose first row is: {row}]\n"
    if part < total:
        foot = (f"\n[NOT COMPLETE: part {part} of {total}, version {version}. Call {tool} again with the same "
                f"arguments and part={part + 1}, up to part={total}, before using this result]")
    else:
        foot = (f"\n[COMPLETE: last part, {part} of {total}, version {version}. A part with another version, or a "
                f"part not read, means: read again from part=1]{pictures}")
    return head + parts[part - 1] + foot
