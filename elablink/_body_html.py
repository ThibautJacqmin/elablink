"""Index eLabFTW HTML by source position without serializing an edited DOM.

Only balanced fragments are editable. A browser's error recovery can silently
move text between siblings, which would make an offset-based edit unsafe.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape, unescape
from html.parser import HTMLParser
import re


_HEADINGS = {f"h{n}" for n in range(1, 7)}
_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_OPAQUE = {"script", "style", "template", "svg", "math", "textarea", "iframe"}
_INLINE = set("a abbr b bdi bdo br cite code del em i img ins kbd mark q s samp small "
              "span strike strong sub sup time u var wbr".split())
_CELL_WRAPPERS = set("b code em i mark p s small span strong sub sup u".split())
_ENTITY = re.compile(r"&(?:#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]+);")


@dataclass(eq=False)
class Node:
    """Half-open source ranges covering the whole node and its inner HTML."""

    tag: str
    start: int
    inner: int
    close: int
    end: int
    attrs: dict = field(default_factory=dict)
    children: list[Node] = field(default_factory=list)

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


class _Parser(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.root = Node("", 0, 0, len(source), len(source))
        self.stack = [self.root]
        try:
            self.feed(source)
            self.close()
        except (AssertionError, IndexError) as error:
            raise ValueError("Malformed HTML. Check the original in eLabFTW.") from error
        if len(self.stack) != 1:
            raise ValueError("Incomplete HTML. Close all non-void tags before editing.")

    def _offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _open(self, tag, attrs):
        start = self._offset()
        inner = start + len(self.get_starttag_text())
        node = Node(tag, start, inner, inner, inner, dict(attrs))
        self.stack[-1].children.append(node)
        return node

    def handle_starttag(self, tag, attrs):
        node = self._open(tag, attrs)
        if tag not in _VOID:
            if len(self.stack) >= 128:
                raise ValueError("HTML nesting is too deep for a targeted edit.")
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        if tag not in _VOID and not any(n.tag in {"svg", "math"} for n in self.stack):
            raise ValueError("Use explicit closing tags for non-void HTML elements.")
        self._open(tag, attrs)

    def handle_endtag(self, tag):
        if len(self.stack) == 1 or self.stack[-1].tag != tag:
            raise ValueError("Mismatched HTML tags. Check the original in eLabFTW.")
        node = self.stack.pop()
        node.close = self._offset()
        node.end = self.source.index(">", node.close) + 1

    def handle_comment(self, data):
        start = self._offset()
        end = self.source.find("-->", start)
        if end < 0:
            raise ValueError("Invalid HTML comment.")
        self.stack[-1].children.append(Node("#comment", start, end + 3, end + 3, end + 3))

    def handle_decl(self, decl):
        raise ValueError("Expected an HTML fragment without declarations.")

    unknown_decl = handle_decl
    handle_pi = handle_decl


def parse(source: str) -> Node:
    """Return a tree for the source, preserving original quoting and whitespace."""
    return _Parser(source).root


def fragment(html: str, *, inline=False) -> str:
    """Validate a replacement independently so it cannot close the outer block."""
    if not isinstance(html, str):
        raise ValueError("Supply the replacement HTML as a string.")
    for node in parse(html).walk():
        if not node.tag:
            continue
        if inline and node.tag not in _INLINE:
            raise ValueError("Use only inline HTML inside a paragraph, without the outer <p>.")
        if node.tag in _OPAQUE | {"object", "embed", "base", "link", "meta", "form"}:
            raise ValueError("Unsupported element in the HTML fragment.")
        if any(name.startswith("on") or name == "srcdoc" for name in node.attrs):
            raise ValueError("Event handlers and embedded documents are unsupported.")
    return html


def plain(value: str) -> str:
    """Escape literal user text for use between existing HTML tags."""
    if not isinstance(value, str):
        raise ValueError("Supply plain text as a string.")
    return escape(value, quote=False)


def _runs(node, source):
    """Yield visible text runs with their original offsets. Never edit attributes."""
    if node.tag in _OPAQUE or node.tag == "#comment":
        return
    cursor = node.inner
    for child in node.children:
        if cursor < child.start:
            yield cursor, child.start
        yield from _runs(child, source)
        cursor = child.end
    if cursor < node.close:
        yield cursor, node.close


def text(node, source):
    return "".join(unescape(source[a:b]) for a, b in _runs(node, source))


def _bounds(raw, first, last):
    """Map two decoded character boundaries back to intact source entities."""
    if "&" not in raw:
        return first, last
    offsets = [first, last]
    shift = 0
    cursor = 0
    for match in _ENTITY.finditer(raw):
        start, end = match.span()
        prefix = raw[cursor:start]
        if unescape(prefix) != prefix:
            raise ValueError("Use complete, semicolon-terminated HTML entities.")
        decoded = unescape(match.group())
        left = start - shift
        right = left + len(decoded)
        diff = end - start - len(decoded)
        if diff:
            for i, index in enumerate((first, last)):
                if left < index < right:
                    raise ValueError("The selection splits an HTML entity.")
                if index >= right:
                    offsets[i] += diff
            shift += diff
        cursor = end
    if unescape(raw[cursor:]) != raw[cursor:]:
        raise ValueError("Use complete, semicolon-terminated HTML entities.")
    return offsets


def text_edit(node, source, old, new):
    """Select exactly one occurrence within one text run, even for overlapping matches."""
    if not isinstance(old, str) or not old:
        raise ValueError("Supply nonempty text to find.")
    replacement = plain(new)
    found = None
    for a, b in _runs(node, source):
        raw = source[a:b]
        decoded = unescape(raw)
        index = decoded.find(old)
        if index < 0:
            continue
        if found is not None or decoded.find(old, index + 1) >= 0:
            raise ValueError("The text occurs more than once. Choose a smaller block or a longer match.")
        start, end = _bounds(raw, index, index + len(old))
        found = a + start, a + end, replacement if new != old else raw[start:end]
    if found is None:
        raise ValueError("No exact match within one text node. Check spelling and formatting boundaries.")
    return found


def simple_edit(node, source, value):
    """Update a single plain or uniformly formatted value without discarding rich content."""
    escaped = plain(value)
    while node.children:
        child = node.children[0]
        if (len(node.children) != 1 or source[node.inner:child.start].strip()
                or source[child.end:node.close].strip()):
            raise ValueError("Mixed formatting. Use a unique text replacement instead.")
        if child.tag == "br":
            return child.start, child.end, escaped
        if child.tag not in _CELL_WRAPPERS | _HEADINGS:
            raise ValueError("This value contains rich content. Use a targeted text replacement.")
        node = child
    original = source[node.inner:node.close]
    return node.inner, node.close, original if unescape(original) == value else escaped


@dataclass
class Block:
    """A paragraph, table or section bounded by sibling headings or its container."""

    id: str
    type: str
    node: Node
    parent: str | None
    end: int
    title: Node | None = None
    level: int | None = None
    intro_end: int | None = None

    @property
    def accordion(self):
        return self.node.tag == "details"

    @property
    def content_end(self):
        return self.node.close if self.accordion else self.end


def index(root):
    """Build a flat outline and keep heading boundaries local to their HTML container."""
    blocks = {}
    counts = {"section": 0, "table": 0, "paragraph": 0}

    def add(kind, node, parent, **kwargs):
        counts[kind] += 1
        key = kind[0] + str(counts[kind])
        block = Block(key, kind, node, parent.id if parent else None, node.end, **kwargs)
        blocks[key] = block
        return block

    def scan(container, outer=None, skip=None):
        stack = []
        for child in container.children:
            tag = child.tag
            if child is skip or tag in _OPAQUE:
                continue
            if tag in _HEADINGS:
                level = int(tag[1])
                while stack and stack[-1].level >= level:
                    stack.pop().end = child.start
            parent = stack[-1] if stack else outer
            if tag in _HEADINGS or tag == "details":
                if parent and parent.intro_end is None:
                    # An inner heading can be wrapped in a div. Stop before that
                    # entire container, so a splice can never unbalance its tags.
                    parent.intro_end = child.start
                if tag == "details":
                    summaries = [c for c in child.children if c.tag == "summary"]
                    if len(summaries) != 1 or summaries[0] is not child.children[0]:
                        raise ValueError("An accordion needs one leading summary.")
                    title = summaries[0]
                    heading = next((c for c in title.children if c.tag in _HEADINGS), None)
                    depth = int(heading.tag[1]) if heading else (parent.level + 1 if parent else 1)
                    block = add("section", child, parent, title=title, level=depth)
                    scan(child, block, skip=title)
                else:
                    block = add("section", child, parent, title=child, level=level)
                    block.end = container.close
                    stack.append(block)
            elif tag == "p":
                add("paragraph", child, parent)
            elif tag == "table":
                add("table", child, parent)
            elif child.children:
                previous = parent.intro_end if parent else None
                scan(child, parent)
                if parent and previous is None and parent.intro_end is not None:
                    parent.intro_end = child.start

    scan(root)
    return blocks


class Table:
    """Physical row and cell coordinates for one simple, rectangular HTML table."""

    def __init__(self, table):
        self.table = table
        self.rows = []
        self.bodies = []
        self.direct = []
        if any(n.tag == "table" and n is not table for n in table.walk()):
            raise ValueError("Nested tables cannot be addressed by row and column.")
        for group in table.children:
            if group.tag in {"thead", "tbody", "tfoot"}:
                if group.tag == "tbody":
                    self.bodies.append(group)
                rows = [r for r in group.children if r.tag == "tr"]
            elif group.tag == "tr":
                self.direct.append(group)
                rows = [group]
            elif group.tag in {"caption", "colgroup", "col", "#comment"}:
                continue
            else:
                raise ValueError("Unexpected content at the top level of the table.")
            for row in rows:
                cells = [c for c in row.children if c.tag in {"td", "th"}]
                if (not cells or len(self.rows) and len(cells) != len(self.rows[0])
                        or any(c.attrs.get(a, "1") != "1" for c in cells for a in ("colspan", "rowspan"))):
                    raise ValueError("Use a rectangular table without merged cells.")
                self.rows.append(cells)
        if not self.rows or self.direct and self.bodies:
            raise ValueError("No unambiguous table grid.")
        self.width = len(self.rows[0])

    def cell(self, row, column):
        if (type(row) is not int or type(column) is not int
                or not 1 <= row <= len(self.rows) or not 1 <= column <= self.width):
            raise ValueError("Row and column must be in range, starting at 1 including headers.")
        return self.rows[row - 1][column - 1]

    def append(self, values):
        if not isinstance(values, list) or len(values) != self.width:
            raise ValueError(f"Supply a list of {self.width} plain text values.")
        row = "<tr>" + "".join(f"<td>{plain(v)}</td>" for v in values) + "</tr>"
        if len(self.bodies) > 1:
            raise ValueError("Choose a table with just one row group for appending.")
        if self.bodies:
            at = self.bodies[0].close
        elif self.direct:
            at = self.direct[-1].end
        else:
            at = next((c.start for c in self.table.children if c.tag == "tfoot"), self.table.close)
            row = f"<tbody>{row}</tbody>"
        return at, at, row


class HTMLDocument:
    """Structure-aware reads and source splices, independent of the transport."""

    def __init__(self, source):
        self.source = source
        self.blocks = index(parse(source))

    def _block(self, key, required=None):
        if not isinstance(key, str) or key not in self.blocks:
            raise ValueError("Unknown block ID. Read the current outline first.")
        block = self.blocks[key]
        if required and block.type != required:
            raise ValueError(f"Choose a {required} ID from the outline.")
        return block

    def _summary(self, block):
        label = " ".join(text(block.title or block.node, self.source).split())
        result = dict(id=block.id, parent=block.parent, type=block.type, text=label[:140])
        if block.type == "section":
            result.update(level=block.level, accordion=block.accordion, text=label)
        if block.type == "table":
            try:
                table = Table(block.node)
            except ValueError as exc:
                result["table_warning"] = str(exc)
            else:
                result.update(rows=len(table.rows), columns=table.width)
        return result

    def outline(self):
        return [self._summary(block) for block in self.blocks.values()]

    def read(self, key):
        block = self._block(key)
        result = self._summary(block)
        html = self.source[block.node.start:block.end]
        result.update(html=html, text=text(parse(html), html))
        if block.type == "table" and "table_warning" not in result:
            table = Table(block.node)
            result["cells"] = [[text(c, self.source) for c in row] for row in table.rows]
        return result

    def edit(self, operation, block_id, **args):
        """Return the one half-open range affected by an operation and its replacement."""
        if operation in ("insert_section", "insert_paragraph"):
            if block_id == "end" and args["position"] == "after":
                at = len(self.source)
            else:
                block = self._block(block_id)
                at = block.node.start if args["position"] == "before" else block.end
            if operation == "insert_paragraph":
                return at, at, "<p>" + plain(args["text"]) + "</p>"
            level = args["level"]
            title = f"<h{level}>{plain(args['title'])}</h{level}>"
            content = fragment(args["content"])
            if args["accordion"]:
                html = f'<details class="mce-accordion"><summary>{title}</summary>{content}</details>'
            else:
                html = title + content
            return at, at, html

        if operation in ("rename_heading", "replace_section"):
            section = self._block(block_id, "section")
            if operation == "rename_heading":
                return simple_edit(section.title, self.source, args["text"])
            end = section.content_end
            if not args["include_subsections"] and section.intro_end is not None:
                end = section.intro_end
            return section.title.end, end, fragment(args["content"])

        if operation == "replace_paragraph":
            node = self._block(block_id, "paragraph").node
            return node.inner, node.close, fragment(args["content"], inline=True)

        if operation in ("update_table_cell", "add_table_row"):
            table = Table(self._block(block_id, "table").node)
            if operation == "add_table_row":
                return table.append(args["values"])
            cell = table.cell(args["row"], args["column"])
            return simple_edit(cell, self.source, args["text"])

        block = self._block(block_id)
        start = block.node.start
        if operation == "delete_body_block":
            return start, block.end, ""
        if operation == "replace_text":
            snippet = self.source[start:block.end]
            a, b, replacement = text_edit(parse(snippet), snippet, args["old"], args["new"])
            return start + a, start + b, replacement
        raise ValueError("Unknown body operation.")


def equivalent(first: str, second: str) -> bool:
    """Allow harmless server changes to entity spelling, quotes and void tags."""
    def signature(source):
        def parts(node):
            if node.tag == "#comment":
                yield source[node.start:node.end]
                return
            yield node.tag, node.attrs
            pos = node.inner
            for child in node.children:
                yield unescape(source[pos:child.start])
                yield from parts(child)
                pos = child.end
            yield unescape(source[pos:node.close])
            yield None
        return list(parts(parse(source)))
    return signature(first) == signature(second)
