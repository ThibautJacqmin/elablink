"""Conservative source splices for Markdown records. No HTML round trip."""

from __future__ import annotations

from dataclasses import dataclass
import re

from markdown_it import MarkdownIt


def _parse(source, *, fragment=False):
    """Use CommonMark line maps, with pipe tables enabled. Never render HTML."""
    env = {}
    tokens = MarkdownIt("commonmark").enable("table").parse(source, env)
    if fragment:
        if env.get("references") or any(
            t.type == "html_block" or any(c.type == "html_inline" for c in t.children or ())
            for t in tokens
        ):
            raise ValueError("Use Markdown without raw HTML or reference definitions.")
        for token in tokens:
            if token.type == "fence":
                lines = source.splitlines()[slice(*token.map)]
                marker = re.escape(token.markup[0]) + "{%d,}" % len(token.markup)
                if len(lines) < 2 or not re.fullmatch(marker, lines[-1].strip()):
                    raise ValueError("Close fenced code before inserting Markdown.")
    return tokens


def _literal(value):
    """Escape inline syntax, including pipes in literal table values."""
    if not isinstance(value, str) or any(c in value for c in "\r\n\0"):
        raise ValueError("Supply one line of plain text.")
    return re.sub(r"([\\\x60*_[\]<>|#~$]|&(?=\w+;))", r"\\\1", value)


def _text(token):
    return "".join(
        "\n" if c.type in ("softbreak", "hardbreak") else c.content
        for c in token.children or () if c.type != "html_inline"
    )


@dataclass
class _Block:
    id: str
    type: str
    parent: str | None
    start: int
    end: int
    label: str
    level: int = 0
    heading_end: int = 0
    intro_end: int | None = None
    lines: tuple = ()


class MarkdownDocument:
    """Address top-level ATX sections, paragraphs and rectangular pipe tables."""

    def __init__(self, source: str):
        self.source = source
        self.newline = "\r\n" if "\r\n" in source else "\n"
        self.offsets = [0] + [m.end() for m in re.finditer(r"\r\n?|\n", source)] + [len(source)]
        self.blocks = {}
        self.tokens = _parse(source)
        self.cell_tokens = {}
        stack = []
        counts = {"section": 0, "table": 0, "paragraph": 0}
        names = {"heading_open": "section", "paragraph_open": "paragraph", "table_open": "table"}
        for i, token in enumerate(self.tokens):
            if token.type == "inline" and token.level == 4 and self.tokens[i - 1].type in ("th_open", "td_open"):
                self.cell_tokens.setdefault(token.map[0], []).append(token)
            if token.level or token.type not in names:
                continue
            kind = names[token.type]
            counts[kind] += 1
            key = kind[0] + str(counts[kind])
            a, b = token.map
            start = self.offsets[a]
            end = self._line_end(b - 1)
            level = 0
            if kind == "section":
                if not token.markup.startswith("#"):
                    raise ValueError("Use ATX headings (# Title) instead of underlined Markdown headings.")
                level = len(token.markup)
                while stack and stack[-1].level >= level:
                    stack.pop().end = start
                if stack and stack[-1].intro_end is None:
                    stack[-1].intro_end = start
            label = self.source[start:self._line_end(a)] if kind == "table" else _text(self.tokens[i + 1])
            block = _Block(key, kind, stack[-1].id if stack else None, start, end, label,
                           level, end, lines=(a, b))
            if level:
                block.end = len(source)
                stack.append(block)
            self.blocks[key] = block

    def _line_end(self, i):
        a, b = self.offsets[i:i + 2]
        return a + len(self.source[a:b].rstrip("\r\n"))

    def _block(self, key, kind=None):
        if not isinstance(key, str) or key not in self.blocks:
            raise ValueError("Unknown block ID. Read the current outline first.")
        block = self.blocks[key]
        if kind and block.type != kind:
            raise ValueError(f"Choose a {kind} ID from the outline.")
        return block

    def _table(self, block):
        """Map physical rows to source spans. The delimiter line has no row number."""
        rows = []
        a, b = block.lines
        for i in range(a, b):
            if i == a + 1:
                continue
            start = self.offsets[i]
            line = self.source[start:self._line_end(i)]
            pipes = [m.start() for m in re.finditer(r"(?<!\\)\|", line)]
            bounds = [-1, *pipes, len(line)]
            if line.lstrip().startswith("|"):
                bounds.pop(0)
            if pipes and not line[pipes[-1] + 1:].strip():
                bounds.pop()
            cells = []
            for left, right in zip(bounds, bounds[1:]):
                raw = line[left + 1:right]
                pos = start + left + 1 + len(raw) - len(raw.lstrip())
                cells.append((pos, pos + len(raw.strip())))
            if not cells or len(cells) != len(self.cell_tokens.get(i, [])):
                raise ValueError("Use a rectangular Markdown table with an explicit cell for each column.")
            rows.append([(start, end, token) for (start, end), token in zip(cells, self.cell_tokens[i])])
        return rows

    def _summary(self, block, text_chars=140):
        label = " ".join(block.label.split())
        data = dict(id=block.id, type=block.type, parent=block.parent, text=label[:text_chars])
        if block.type == "section":
            data.update(level=block.level, accordion=False, text=label)
        if block.type == "table":
            try:
                rows = self._table(block)
            except ValueError as exc:
                data["table_warning"] = str(exc)
            else:
                data.update(rows=len(rows), columns=len(rows[0]))
        return data

    def outline(self, text_chars=140):
        return [self._summary(block, text_chars) for block in self.blocks.values()]

    def read(self, block_id):
        block = self._block(block_id)
        result = self._summary(block)
        result["markdown"] = self.source[block.start:block.end]
        result["text"] = "\n".join(
            _text(t) for t in self.tokens
            if t.type == "inline" and t.map and block.start <= self.offsets[t.map[0]] < block.end
        )
        if block.type == "table" and "table_warning" not in result:
            result["cells"] = [[_text(token) for _, _, token in row] for row in self._table(block)]
        return result

    def _content(self, content, *, paragraph=False):
        if not isinstance(content, str) or "\0" in content:
            raise ValueError("Supply Markdown as a string.")
        content = re.sub(r"\r\n?|\n", self.newline, content.strip("\r\n"))
        tokens = _parse(content, fragment=True)
        if paragraph and (len(tokens) != 3 or tokens[0].type != "paragraph_open"):
            raise ValueError("Supply exactly one Markdown paragraph.")
        return content

    def _separate(self, start, end, text):
        """Keep blank lines around new blocks without reformatting their neighbors."""
        nl = self.newline
        if start:
            left = self.source[max(0, start - 4):start]
            text = nl * (0 if left.endswith(nl * 2) else 1 if left.endswith(nl) else 2) + text
        if end < len(self.source):
            right = self.source[end:end + 4]
            text += nl * (0 if right.startswith(nl * 2) else 1 if right.startswith(nl) else 2)
        return start, end, text

    def _text_edit(self, block, old, new):
        """Verify the splice changes one visible text token and no markup or URL."""
        if not isinstance(old, str) or not old:
            raise ValueError("Supply nonempty text to find.")
        a = self.source.find(old, block.start, block.end)
        if a < 0 or self.source.find(old, a + 1, block.end) >= 0:
            raise ValueError("Choose one unique literal occurrence in this Markdown block.")
        b = a + len(old)
        replacement = _literal(new)
        target = None
        for i, t in enumerate(self.tokens):
            if t.type != "inline" or not t.map or not self.offsets[t.map[0]] <= a < self.offsets[t.map[1]]:
                continue
            parent = self.tokens[i - 1]
            if not (parent.level == 0 and parent.type in ("heading_open", "paragraph_open")
                    or parent.level == 3 and parent.type in ("td_open", "th_open")):
                continue
            for child in t.children:
                if child.type == "text" and old in child.content:
                    target = child
        if target is None:
            raise ValueError("Choose visible text outside code, URLs and Markdown syntax.")
        if old == new:
            return a, b, old

        def signature(tokens):
            for token in tokens:
                value = "" if token.type == "inline" else token.content
                if token is target:
                    value = value.replace(old, new, 1)
                yield token.type, token.markup, token.attrs, value
                yield from signature(token.children or ())

        candidate = self.source[:a] + replacement + self.source[b:]
        if list(signature(self.tokens)) != list(signature(_parse(candidate))):
            raise ValueError("This change would alter Markdown formatting. Replace the paragraph explicitly.")
        return a, b, replacement

    def edit(self, operation, block_id, **args):
        """Return the raw source range and replacement for one validated operation."""
        if operation in ("insert_section", "insert_paragraph"):
            if block_id == "end" and args["position"] == "after":
                at = len(self.source)
            else:
                block = self._block(block_id)
                at = block.start if args["position"] == "before" else block.end
            if operation == "insert_paragraph":
                text = self._content(_literal(args["text"]), paragraph=True)
            else:
                if args["accordion"]:
                    raise ValueError("Accordions require HTML. Insert an ordinary Markdown heading.")
                text = "#" * args["level"] + " " + _literal(args["title"])
                content = self._content(args["content"])
                if content:
                    text += self.newline * 2 + content
            _, _, insertion = self._separate(at, at, text)
            line = len(re.findall(r"\r\n?|\n", self.source[:at] + insertion[:insertion.index(text)]))
            kind = "paragraph_open" if operation == "insert_paragraph" else "heading_open"
            if not any(t.type == kind and t.level == 0 and t.map[0] == line
                       for t in _parse(self.source[:at] + insertion + self.source[at:])):
                raise ValueError("Cannot insert inside an open Markdown fence or HTML block.")
            return at, at, insertion

        if operation in ("rename_heading", "replace_section"):
            section = self._block(block_id, "section")
            if operation == "rename_heading":
                raw = self.source[section.start:section.heading_end]
                start = re.match(r" *#+[ \t]*", raw).end()
                if not section.label or re.sub(r"[ \t]+#+$", "", raw[start:].rstrip()) != section.label:
                    raise ValueError("Only plain Markdown headings can be renamed.")
                at = section.start + start
                return at, at + len(section.label), _literal(args["text"])
            end = section.end if args["include_subsections"] else section.intro_end or section.end
            value = self._content(args["content"])
            if not value:
                return section.heading_end, end, self.newline * 2 if end < len(self.source) else ""
            return self._separate(section.heading_end, end, value)

        if operation == "replace_paragraph":
            block = self._block(block_id, "paragraph")
            return block.start, block.end, self._content(args["content"], paragraph=True)

        if operation in ("update_table_cell", "add_table_row"):
            table = self._block(block_id, "table")
            rows = self._table(table)
            if operation == "add_table_row":
                values = args["values"]
                if not isinstance(values, list) or len(values) != len(rows[0]):
                    raise ValueError("Supply one plain value for each Markdown table column.")
                row = "| " + " | ".join(_literal(value) for value in values) + " |"
                return table.end, table.end, self.newline + row
            r, c = args["row"], args["column"]
            if type(r) is not int or type(c) is not int or not (1 <= r <= len(rows) and 1 <= c <= len(rows[0])):
                raise ValueError("Use 1-based Markdown cell coordinates including the header.")
            a, b, token = rows[r - 1][c - 1]
            if any(t.type != "text" for t in token.children):
                raise ValueError("Rich cell. Use a unique text replacement instead.")
            value = _literal(args["text"])
            if _text(token) == args["text"]:
                return a, b, self.source[a:b]
            # Clearing the outside cell of a borderless row can shift adjacent values.
            proposal = MarkdownDocument(self.source[:a] + value + self.source[b:])
            expected = self.read(block_id)["cells"]
            expected[r - 1][c - 1] = args["text"]
            if proposal.read(block_id).get("cells") != expected:
                raise ValueError("This value would change the Markdown table structure.")
            return a, b, value

        block = self._block(block_id)
        if operation == "delete_body_block":
            return block.start, block.end, ""
        if operation == "replace_text":
            return self._text_edit(block, args["old"], args["new"])
        raise ValueError("Unknown body operation.")
