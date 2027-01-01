"""Index eLabFTW HTML by source position without serializing an edited DOM.

Only balanced fragments are editable. A browser's error recovery can silently
move text between siblings, which would make an offset-based edit unsafe.
"""
from __future__ import annotations

from bisect import bisect_left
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
_MATH = re.compile(r"\\[(\[]|\$\$|(?<!\\)\$(?=[^\s$])[^$\r\n]+\$")
_LISTS = {"ul", "ol"}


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
    """Yield raw text and offsets. A visual line break has no editable text range."""
    if node.tag in _OPAQUE or node.tag == "#comment":
        return
    if node.tag == "br":
        yield None, "\n"
        return
    cursor = node.inner
    for child in node.children:
        if cursor < child.start:
            yield cursor, source[cursor:child.start]
        yield from _runs(child, source)
        cursor = child.end
    if cursor < node.close:
        yield cursor, source[cursor:node.close]


def text(node, source):
    return "".join(unescape(raw) for _, raw in _runs(node, source))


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
    visible = text(node, source)
    first = visible.find(old)
    if first < 0:
        raise ValueError("No exact match. Check spelling and formatting boundaries.")
    if visible.find(old, first + 1) >= 0:
        raise ValueError("match_not_unique: choose a smaller block or a longer match.")
    for a, raw in _runs(node, source):
        if a is None:
            continue
        decoded = unescape(raw)
        index = decoded.find(old)
        if index < 0:
            continue
        start, end = _bounds(raw, index, index + len(old))
        return a + start, a + end, replacement if new != old else raw[start:end]
    raise ValueError("match_spans_formatting: choose text within a single formatting run.")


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
    """Source span and hierarchy of a selectable unit within a document."""

    id: str
    type: str
    node: Node
    parent: str | None
    end: int
    title: Node | None = None
    level: int | None = None
    intro_end: int | None = None
    image: Node | None = None
    item_index: int | None = None

    @property
    def accordion(self):
        return self.node.tag == "details"

    @property
    def content_end(self):
        return self.node.close if self.accordion else self.end


def _image(node, source):
    """Classify a sole image inside a paragraph or a figure, including linked images."""
    photos = [child for child in node.walk() if child.tag == "img"]
    if len(photos) != 1 or (node.tag == "p" and text(node, source).strip()):
        return None
    return photos[0]


def _image_width(image):
    """Prefer a CSS width over the legacy attribute. Keep relative units explicit."""
    width = image.attrs.get("width") or ""
    for property_value in (image.attrs.get("style") or "").split(";"):
        key, sep, value = property_value.partition(":")
        if sep and key.strip().lower() == "width":
            width = value.split("!", 1)[0].strip()
    pixels = re.fullmatch(r"\s*(\d{1,9})(?:px)?\s*", width, re.I)
    return int(pixels[1]) if pixels else width or None


def index(root, source):
    """Build a flat outline and keep heading boundaries local to their HTML container."""
    blocks = {}
    counts = {}

    def add(kind, node, parent, **kwargs):
        prefix = {"list_item": "i", "image": "g"}.get(kind, kind[0])
        # Preserve the pN sequence of earlier clients for image-only paragraphs.
        if node.tag == "p":
            prefix = "p"
        counts[prefix] = counts.get(prefix, 0) + 1
        key = prefix + str(counts[prefix])
        block = Block(key, kind, node, parent.id if parent else None, node.end, **kwargs)
        blocks[key] = block
        return block

    def scan(container, outer=None, skip=None, *, lists_only=False):
        stack = []
        for child in container.children:
            tag = child.tag
            if child is skip or tag in _OPAQUE:
                continue
            if lists_only and tag not in _LISTS:
                # Table cells stay independently addressable by row and column.
                # Expose contained lists without renumbering existing paragraphs.
                if child.children:
                    scan(child, outer, lists_only=True)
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
                    depth = int(heading.tag[1]) if heading else ((parent.level or 0) + 1 if parent else 1)
                    block = add("section", child, parent, title=title, level=depth)
                    scan(child, block, skip=title)
                else:
                    block = add("section", child, parent, title=child, level=level)
                    block.end = container.close
                    stack.append(block)
            elif tag == "p":
                img = _image(child, source)
                add("image" if img else "paragraph", child, parent, image=img)
            elif tag in {"img", "figure"} and (img := _image(child, source)):
                add("image", child, parent, image=img)
            elif tag in _LISTS:
                listing = add("list", child, parent)
                for i, item in enumerate(_items(child), 1):
                    entry = add("list_item", item, listing, item_index=i)
                    scan(item, entry, lists_only=lists_only)
            elif tag == "table":
                table = add("table", child, parent)
                scan(child, table, lists_only=True)
            elif child.children:
                previous = parent.intro_end if parent else None
                scan(child, parent)
                if parent and previous is None and parent.intro_end is not None:
                    parent.intro_end = child.start

    scan(root)
    return blocks


def _items(node):
    """Use direct children only, never count a nested list's items in its parent."""
    return [child for child in node.children if child.tag == "li"]


def _value(text_value, html):
    """Accept an escaped literal or an explicit inline fragment, never both."""
    if (text_value is None) == (html is None):
        raise ValueError("Supply exactly one of text or html.")
    return plain(text_value) if html is None else fragment(html, inline=True)


def _whole(html, tags):
    """Require one complete replacement element without sibling markup."""
    root = parse(fragment(html))
    if len(root.children) != 1 or root.children[0].tag not in tags:
        raise ValueError("Supply exactly one complete " + " or ".join(sorted(tags)) + " element.")
    node = root.children[0]
    if html[:node.start].strip() or html[node.end:].strip():
        raise ValueError("Unexpected text outside the replacement element.")
    return node


def _list_edit(operation, node, args, html):
    if operation == "replace_list":
        replacement = _whole(html, _LISTS)
        if not _items(replacement) or any(c.tag not in {"li", "#comment"} for c in replacement.children):
            raise ValueError("The replacement list needs list items.")
        return node.start, node.end, html
    if operation == "delete_list_item":
        return node.start, node.end, ""
    value = _value(args.get("text"), html)
    if operation == "insert_list_item":
        items = _items(node)
        number = args["index"]
        if type(number) is not int or not 1 <= number <= len(items) + 1:
            raise ValueError("Insert at a one-based item index or one past the last item.")
        at = node.close if number > len(items) else items[number - 1].start
        return at, at, f"<li>{value}</li>"
    # Keep nested lists intact when replacing the label of their parent item.
    stop = next((child.start for child in node.children
                 if any(n.tag in _LISTS for n in child.walk())), node.close)
    return node.inner, stop, value


def _opening(node, source, tag):
    """Inherit row styling, never duplicate a document ID or an event handler."""
    attrs = {k: v for k, v in node.attrs.items() if k != "id" and not k.startswith("on")}
    if node.tag == tag and attrs == node.attrs:
        return source[node.start:node.inner]
    fields = "".join(
        " " + k + (f'="{escape(v, quote=True)}"' if v is not None else "")
        for k, v in attrs.items()
    )
    return f"<{tag}{fields}>"


def _physical_rows(table):
    """Return original row nodes, never expanding merged cells or nested tables."""
    for group in table.children:
        if group.tag in {"thead", "tbody", "tfoot"}:
            for row in group.children:
                if row.tag == "tr":
                    yield group.tag, row
        elif group.tag == "tr":
            yield group.tag, group


def _cells(row):
    return [c for c in row.children if c.tag in {"td", "th"}]


class Table:
    """Physical row and cell coordinates for one simple, rectangular HTML table."""

    def __init__(self, table):
        self.table = table
        if any(n.tag == "table" and n is not table for n in table.walk()):
            raise ValueError("Nested tables cannot be addressed by row and column.")
        allowed = {"thead", "tbody", "tfoot", "tr", "caption", "colgroup", "col", "#comment"}
        if any(c.tag not in allowed for c in table.children):
            raise ValueError("Unexpected content at the top level of the table.")
        self.bodies = [c for c in table.children if c.tag == "tbody"]
        self.direct = [c for c in table.children if c.tag == "tr"]
        physical = list(_physical_rows(table))
        if not physical or self.direct and self.bodies:
            raise ValueError("No unambiguous table grid.")
        self.groups, self.trs = zip(*physical)
        self.rows = [_cells(row) for row in self.trs]
        self.width = len(self.rows[0])
        if (not self.width or any(len(row) != self.width for row in self.rows)
                or any(cell.attrs.get(a, "1") != "1" for row in self.rows
                       for cell in row for a in ("colspan", "rowspan"))):
            raise ValueError("Use a rectangular table without merged cells.")

    def cell(self, row, column):
        if (type(row) is not int or type(column) is not int
                or not 1 <= row <= len(self.rows) or not 1 <= column <= self.width):
            raise ValueError("Row and column must be in range, starting at 1 including headers.")
        return self.rows[row - 1][column - 1]

    def delete(self, number):
        """Remove exactly one physical row, preserving adjacent whitespace."""
        self.cell(number, 1)
        if len(self.rows) == 1:
            raise ValueError("To remove the last row, delete or replace the entire table.")
        row = self.trs[number - 1]
        return row.start, row.end, ""

    def insert(self, source, values, values_html, index=None):
        """Insert before a physical row, or append in the body before any footer."""
        if (values is None) == (values_html is None):
            raise ValueError("Supply exactly one of values or values_html.")
        data = values if values is not None else values_html
        if not isinstance(data, list) or len(data) != self.width:
            raise ValueError(f"Supply a list of {self.width} strings, one per column.")
        content = [plain(v) if values is not None else fragment(v, inline=True) for v in data]
        if index is not None and (type(index) is not int or not 1 <= index <= len(self.rows) + 1):
            raise ValueError("Insert at a one-based row index or one past the last row.")
        if len(self.bodies) > 1:
            raise ValueError("Choose a table with just one body for row insertion.")
        append = index is None or index > len(self.rows)
        if not append:
            at = self.trs[index - 1].start
            group = self.groups[index - 1]
        elif self.bodies or self.direct:
            at = self.bodies[0].close if self.bodies else self.direct[-1].end
            group = "tbody"
        else:
            at = next((c.start for c in self.table.children if c.tag == "tfoot"), self.table.close)
            group = "tbody"

        # With no preceding row, use the row being displaced as a template.
        template = max(0, bisect_left([tr.start for tr in self.trs], at) - 1)
        cells = self.rows[template]
        data_row = group != "thead" and all(c.tag == "th" for c in cells)
        parts = [_opening(self.trs[template], source, "tr")]
        for cell, value in zip(cells, content):
            tag = "td" if data_row else cell.tag
            parts.append(_opening(cell, source, tag) + value + f"</{tag}>")
        row = "".join(parts) + "</tr>"
        if append and not (self.bodies or self.direct):
            row = f"<tbody>{row}</tbody>"
        return at, at, row


class HTMLDocument:
    """Structure-aware reads and source splices, independent of the transport."""

    def __init__(self, source):
        self.source = source
        root = parse(source)
        self.blocks = index(root, source)
        # A section may cover dozens of child blocks. Index each feature once,
        # then test its presence with a range lookup instead of parsing each slice.
        self.features = {
            "has_image": [n.start for n in root.walk() if n.tag == "img"],
            "has_link": [n.start for n in root.walk() if n.tag == "a" and "href" in n.attrs],
            "has_math": [m.start() for m in _MATH.finditer(source)],
        }

    def _block(self, key, required=None):
        if not isinstance(key, str) or key not in self.blocks:
            raise ValueError("block_not_found: unknown block ID. Read the current outline first.")
        block = self.blocks[key]
        if required and block.type != required and not (required == "paragraph" and block.node.tag == "p"):
            raise ValueError(f"Choose a {required} ID from the outline.")
        return block

    def _summary(self, block, text_chars=140):
        label = " ".join(text(block.title or block.node, self.source).split())
        result = dict(id=block.id, parent=block.parent, type=block.type, text=label[:text_chars],
                      source_length=block.end - block.node.start)
        for flag, positions in self.features.items():
            idx = bisect_left(positions, block.node.start)
            result[flag] = idx < len(positions) and positions[idx] < block.end
        if block.type == "image":
            alt = block.image.attrs.get("alt") or ""
            result.update(src=block.image.attrs.get("src"), width=_image_width(block.image),
                          alt=alt, text=(label or alt)[:text_chars])
        if block.type == "list":
            result.update(ordered=block.node.tag == "ol", items=len(_items(block.node)))
        if block.type == "list_item":
            result["index"] = block.item_index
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

    def outline(self, text_chars=140):
        return [self._summary(block, text_chars) for block in self.blocks.values()]

    def read(self, key):
        block = self._block(key)
        result = self._summary(block)
        html = self.source[block.node.start:block.end]
        result.update(html=html, text=text(parse(html), html))
        if block.type == "table":
            # Merged tables are still readable by their physical cells. Do not
            # invent a grid coordinate where rowspan or colspan is ambiguous.
            rows = [_cells(row) for _, row in _physical_rows(block.node)]
            result["cells"] = [[text(c, self.source) for c in row] for row in rows]
            result["cells_html"] = [
                [self.source[c.inner:c.close] for c in row] for row in rows
            ]
        return result

    def _anchor(self, block_id, position):
        if position not in ("before", "after"):
            raise ValueError("Choose 'before' or 'after'.")
        if block_id == "end" and position == "after":
            return len(self.source)
        block = self._block(block_id)
        if block.type == "list_item":
            raise ValueError("Use the whole list as an insertion anchor, or insert a list item.")
        return block.node.start if position == "before" else block.end

    def _move(self, block_id, target_block_id, position):
        """Rotate untouched source slices. No reparsing or reformatting during movement."""
        moving = self._block(block_id)
        if moving.type == "list_item":
            raise ValueError("Move the whole list or edit an individual list item.")
        start, end = moving.node.start, moving.end
        at = self._anchor(target_block_id, position)
        if target_block_id == block_id or start < at < end:
            raise ValueError("Cannot move a block into itself.")
        if target_block_id != "end":
            target = self._block(target_block_id)
            if start <= target.node.start and target.end <= end:
                raise ValueError("Choose a destination outside the block being moved.")
        value = self.source[start:end]
        if at <= start:
            return at, end, value + self.source[at:start]
        return start, at, self.source[end:at] + value

    def edit(self, operation, block_id, **args):
        """Return the one half-open range affected by an operation and its replacement."""
        html = args.get("html", args.get("content"))
        if operation == "move_block":
            return self._move(block_id, args["target_block_id"], args["position"])
        if operation in ("insert_section", "insert_paragraph", "insert_block"):
            at = self._anchor(block_id, args["position"])
            if operation == "insert_block":
                value = fragment(html)
                if not value.strip():
                    raise ValueError("Supply a nonempty HTML fragment.")
                return at, at, value
            if operation == "insert_paragraph":
                return at, at, "<p>" + _value(args.get("text"), html) + "</p>"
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

        if operation in ("replace_list", "insert_list_item", "replace_list_item", "delete_list_item"):
            kind = "list" if operation in ("replace_list", "insert_list_item") else "list_item"
            return _list_edit(operation, self._block(block_id, kind).node, args, html)

        if operation == "replace_table":
            node = self._block(block_id, "table").node
            replacement = _whole(html, {"table"})
            if not any(_cells(row) for _, row in _physical_rows(replacement)):
                raise ValueError("Supply a table with at least one row and cell.")
            return node.start, node.end, html

        if operation in ("update_table_cell", "add_table_row", "insert_table_row", "delete_table_row"):
            table = Table(self._block(block_id, "table").node)
            if operation in ("add_table_row", "insert_table_row"):
                idx = args["index"] if operation == "insert_table_row" else None
                if operation == "insert_table_row" and idx is None:
                    raise ValueError("Supply a one-based row index.")
                return table.insert(self.source, args.get("values"), args.get("values_html"), idx)
            if operation == "delete_table_row":
                return table.delete(args["index"])
            cell = table.cell(args["row"], args["column"])
            if html is not None:
                return cell.inner, cell.close, _value(args.get("text"), html)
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


_BLOCK = _HEADINGS | _LISTS | {
    "", "article", "aside", "blockquote", "br", "caption", "details", "div", "figcaption",
    "figure", "footer", "header", "hr", "li", "main", "p", "pre", "section", "summary",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr",
}


def _normalized(raw, significant, left, right):
    """Collapse only ordinary HTML whitespace, never nonbreaking or mathematical spaces."""
    value = unescape(raw)
    if significant or _MATH.search(value):
        return value
    value = re.sub(r"[ \f\t\r\n]+", " ", value)
    if left in _BLOCK:
        value = value.lstrip(" ")
    if right in _BLOCK:
        value = value.rstrip(" ")
    return value


def equivalent(first: str, second: str) -> bool:
    """Compare saved HTML after normalizing entities, ordinary whitespace and void tags.

    Code, preformatted sections and embedded formulas remain whitespace-sensitive.
    Never serialize the normalized tree back into the stored main text.
    """
    def signature(source):
        def parts(node, significant=False):
            if node.tag == "#comment":
                yield source[node.start:node.end]
                return
            yield node.tag, node.attrs
            style = (node.attrs.get("style") or "").lower()
            significant = (significant or node.tag in _OPAQUE or node.tag in {"code", "pre"}
                           or "white-space" in style or "math" in (node.attrs.get("class") or "").lower())
            pos = node.inner
            previous = node.tag
            for child in node.children:
                yield _normalized(source[pos:child.start], significant, previous, child.tag)
                yield from parts(child, significant)
                previous = child.tag
                pos = child.end
            yield _normalized(source[pos:node.close], significant, previous, node.tag)
            yield None
        return list(parts(parse(source)))
    return signature(first) == signature(second)
