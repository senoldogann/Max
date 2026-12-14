"""The open-element stack behind the page reader (``maxd.web.text``).

One stack holds every open non-void element up to a depth cap; indices into
it mark where the skipped region and the main region start and which element
is the title, the open anchor or the open ``pre``. Skipping and in-main are
derived from those indices, so a region ends exactly when its element is
popped, however that happens: its own or an ancestor's end tag, or an
implied end tag. Past the cap, elements are counted instead of stacked, so
a hostile page costs linear time.

Each entry also stores its namespace (html, svg or math) and whether it is
an integration point, decided when it is pushed, and index lists hold the
open boundary and special elements. Every per-tag question (the foreign
root, a scope boundary above an element, the innermost element of a name)
is then a comparison with the last entry of a list, never a stack walk, so
a page that holds the stack at the cap still costs O(1) per tag.
"""

from bisect import bisect_left
from collections import Counter

from maxd.web import html_rules as _rules

# The boundary lists kept per scope kind: the general scope, table scope,
# and the stop sets of the li and dt/dd implied-end searches.
_BOUNDARY_KINDS = ("scope", "table", "li", "dt")
# The table context a table-part start tag clears back to: a cell clears to
# its row (or section or table), a row to its section or table, the rest to
# the table itself.
_ROW_CONTEXT = ("table", "tbody", "thead", "tfoot", "tr")
_SECTION_CONTEXT = ("table", "tbody", "thead", "tfoot")
# The HTML elements whose innermost index the table rules ask for: the
# contexts above, plus the cell and caption a nested table may sit in.
# An index list per name, so a foreign ``tr``/``tbody`` is never taken
# for a table context and no question walks the stack.
_HTML_TABLE_INDEXED = (*_ROW_CONTEXT, "td", "th", "caption")


class StackMixin:
    """Stack state and the tree-builder rules that pop it. Mixed into the reader."""

    def _init_stack(self) -> None:
        self._stack: list[str] = []
        self._namespace: list[str] = []
        self._integration: list[bool] = []
        self._positions: dict[str, list[int]] = {}
        self._boundaries: dict[str, list[int]] = {kind: [] for kind in _BOUNDARY_KINDS}
        self._special_at: list[int] = []
        self._foreign_roots: list[int] = []
        self._html_at: list[int] = []
        self._html_template_at: list[int] = []
        self._html_table_at: dict[str, list[int]] = {name: [] for name in _HTML_TABLE_INDEXED}
        self._hidden_formatting_at: list[int] = []
        self._open: Counter[str] = Counter()
        self._overflow: Counter[str] = Counter()
        self._overflow_depth = 0
        self._overflow_skip = 0
        self._skip_at: int | None = None
        self._main_at: int | None = None
        self._title_at: int | None = None
        self._anchor_at: int | None = None
        self._pre_at: int | None = None
        self._hide_rest = False
        self._plaintext = False
        self._suppress_cdata = False

    def _close_anchor(self, index: int) -> None:
        raise NotImplementedError

    def _skipping(self) -> bool:
        return self._hide_rest or self._skip_at is not None or self._overflow_skip > 0

    def _context(self) -> str:
        """The namespace a child of the current node is inserted in."""
        if not self._stack or self._integration[-1]:
            return "html"
        return self._namespace[-1]

    def _foreign_root(self) -> int | None:
        """The outermost ``svg``/``math`` of the foreign content we are in.

        ``None`` in HTML content, including inside an integration point
        (``foreignObject``/``desc``/an SVG ``title``, a MathML text element
        or an HTML ``annotation-xml``) nested in foreign content.
        """
        if self._context() == "html":
            return None
        return self._foreign_roots[-1]

    def _push(
        self, tag: str, *, skip: bool, hidden_formatting: bool, annotation_html: bool
    ) -> int | None:
        """Push ``tag``, or count it past the depth cap; ``None`` when counted or void.

        ``annotation_html`` is the ``annotation-xml`` encoding flag: only
        then is it an integration point whose children are HTML.
        """
        context = self._context()
        if tag in _rules.VOID_TAGS and context == "html":
            return None
        if len(self._stack) >= _rules.MAX_DEPTH:
            self._overflow[tag] += 1
            self._overflow_depth += 1
            if skip:
                self._overflow_skip += 1
            return None
        # A foreign element keeps the namespace it was inserted in: a
        # ``math`` inside an ``svg`` stays an SVG element, and only an
        # ``svg``/``math`` in HTML content starts foreign content.
        namespace = context if context != "html" else tag if tag in {"svg", "math"} else "html"
        if tag == "svg" and self._stack[-1:] == ["annotation-xml"] and context == "math":
            # An ``svg`` inside an ``annotation-xml`` without an HTML
            # encoding is a new SVG foreign root, not a MathML element.
            namespace, context = "svg", "html"
        integration = (namespace == "svg" and tag in _rules.SVG_INTEGRATION_TAGS) or (
            namespace == "math"
            and (
                tag in _rules.MATH_INTEGRATION_TAGS or (tag == "annotation-xml" and annotation_html)
            )
        )
        index = len(self._stack)
        self._stack.append(tag)
        self._namespace.append(namespace)
        self._integration.append(integration)
        self._positions.setdefault(tag, []).append(index)
        self._open[tag] += 1
        if context == "html" and namespace != "html":
            self._foreign_roots.append(index)
        if namespace == "html":
            self._html_at.append(index)
            if tag == "template":
                self._html_template_at.append(index)
            if tag in self._html_table_at:
                self._html_table_at[tag].append(index)
        if hidden_formatting:
            self._hidden_formatting_at.append(index)
        if tag in _rules.SPECIAL_TAGS:
            self._special_at.append(index)
        self._record_boundaries(tag, namespace, integration, index)
        return index

    def _record_boundaries(self, tag: str, namespace: str, integration: bool, index: int) -> None:
        """File ``index`` under each scope kind this element is a boundary for.

        A scope boundary is an HTML element of the scope list, a foreign
        integration point, or a MathML ``annotation-xml`` (a boundary with
        or without an HTML encoding; only its integration status depends
        on the encoding). An HTML boundary name inside foreign content
        (a ``td`` in an ``svg``) ends no scope.
        """
        foreign_boundary = integration or (tag == "annotation-xml" and namespace == "math")
        if (namespace == "html" and tag in _rules.SCOPE_BOUNDARIES) or foreign_boundary:
            self._boundaries["scope"].append(index)
        # Only an HTML ``template`` is a table-scope boundary; a template
        # in MathML or SVG is an ordinary foreign element.
        if tag in _rules.TABLE_SCOPE_BOUNDARIES and namespace == "html":
            self._boundaries["table"].append(index)
        for kind in ("li", "dt"):
            stop = _rules.IMPLIED_STOP[kind]
            if tag in stop and (tag not in _rules.INTEGRATION_TAGS or foreign_boundary):
                if tag == "template" and namespace != "html":
                    continue
                self._boundaries[kind].append(index)

    def _close_overflow(self, tag: str) -> None:
        """An end tag past the depth cap closes a counted element, never a stacked one."""
        if not self._overflow[tag]:
            return
        self._overflow[tag] -= 1
        self._overflow_depth -= 1
        if not self._overflow_depth:
            self._overflow_skip = 0

    def _innermost(self, tag: str) -> int | None:
        positions = self._positions.get(tag)
        return positions[-1] if positions else None

    def _innermost_html(self, tag: str) -> int | None:
        """The innermost open HTML element named ``tag`` (table rules only)."""
        indices = self._html_template_at if tag == "template" else self._html_table_at[tag]
        return indices[-1] if indices else None

    def _boundary_above(self, index: int, kind: str) -> bool:
        """Whether a boundary element of scope ``kind`` is open above ``index``."""
        boundaries = self._boundaries[kind]
        return bool(boundaries) and boundaries[-1] > index

    def _special_between(self, index: int, end: int) -> bool:
        """Whether a special element is open strictly between two indices."""
        at = bisect_left(self._special_at, index + 1)
        return at < len(self._special_at) and self._special_at[at] < end

    def _plain_above(self, index: int, tags: frozenset[str]) -> bool:
        """Whether an element named in ``tags`` is open above ``index``."""
        return any((at := self._innermost(tag)) is not None and at > index for tag in tags)

    def _pop_through(self, index: int, *, cause: str) -> None:
        # A template is an active-formatting marker: a hidden formatting
        # element inside a popped template is not reconstructed outside it.
        templates = self._html_template_at
        at_template = bisect_left(templates, index)
        marker = templates[at_template] if at_template < len(templates) else None
        while self._hidden_formatting_at and self._hidden_formatting_at[-1] >= index:
            at = self._hidden_formatting_at.pop()
            if self._stack[at] != cause and not (marker is not None and at > marker):
                # A hidden formatting element popped by a block end tag is
                # reconstructed around later text; hide the rest instead.
                self._hide_rest = True
        for at in range(len(self._stack) - 1, index - 1, -1):
            name = self._stack[at]
            self._open[name] -= 1
            self._positions[name].pop()
        del self._stack[index:]
        del self._namespace[index:]
        del self._integration[index:]
        for boundaries in self._boundaries.values():
            while boundaries and boundaries[-1] >= index:
                boundaries.pop()
        for indices in self._html_table_at.values():
            while indices and indices[-1] >= index:
                indices.pop()
        for indices in (
            self._special_at,
            self._foreign_roots,
            self._html_at,
            self._html_template_at,
        ):
            while indices and indices[-1] >= index:
                indices.pop()
        if self._skip_at is not None and index <= self._skip_at:
            self._skip_at = None
        if self._main_at is not None and index <= self._main_at:
            self._main_at = None
        if self._title_at is not None and index <= self._title_at:
            self._title_at = None
        if self._pre_at is not None and index <= self._pre_at:
            self._pre_at = None
        if self._anchor_at is not None and index <= self._anchor_at:
            self._anchor_at = None
            self._anchor = None
            self._anchor_words = False

    def _break_out_of_foreign(self, tag: str, attributes: dict[str, str]) -> None:
        """A breakout start tag pops open ``svg``/``math`` elements, as a browser does."""
        if self._overflow_depth:
            return
        if tag not in _rules.BREAKOUT_TAGS and not (
            tag == "font" and any(name in attributes for name in ("color", "face", "size"))
        ):
            return
        candidate = self._foreign_root()
        if candidate is not None:
            # Pop until an HTML element or an integration point is the
            # parent: an ``svg`` root under a plain ``annotation-xml``
            # takes the ``math`` around it with it, as a browser does.
            root = len(self._foreign_roots) - 1
            while (
                root > 0
                and self._namespace[candidate - 1] != "html"
                and not self._integration[candidate - 1]
            ):
                root -= 1
                candidate = self._foreign_roots[root]
            self._pop_through(candidate, cause=tag)

    def _clear_to_table_context(self, tag: str) -> None:
        """A table-part start tag pops foster-parented elements above its context.

        Anything open above the innermost table context (the row for a
        cell, the section for a row, the table for the rest) was
        foster-parented out of the table by a browser, so it does not
        contain the new part: a later end tag must not pop through a
        hidden element sitting there. A table-scope boundary (an HTML
        template) above the context keeps what is inside it open.
        """
        names = (
            _ROW_CONTEXT if tag in {"td", "th"} else _SECTION_CONTEXT if tag == "tr" else ("table",)
        )
        found = [at for name in names if (at := self._innermost_html(name)) is not None]
        if not found:
            return
        context = max(found)
        if context < len(self._stack) - 1 and not self._boundary_above(context, "table"):
            self._close_anchor(context + 1)
            self._pop_through(context + 1, cause=tag)

    def _close_table_in_table(self) -> None:
        """A ``table`` start tag in table context closes the open table.

        In a cell, a caption or a template a nested table stays nested,
        as in a browser; anywhere else inside a table (its sections and
        rows included) the second table ends the first, so what follows
        is body content and not foster-parented table content.
        """
        table = self._innermost_html("table")
        if table is None:
            return
        inner = [
            at
            for name in ("td", "th", "caption", "template")
            if (at := self._innermost_html(name)) is not None
        ]
        if inner and max(inner) > table:
            return
        self._close_anchor(table)
        self._pop_through(table, cause="table")

    def _close_head(self, tag: str) -> None:
        """Body content ends an unclosed head, as a browser does."""
        if self._overflow_depth or self._stack[-1:] != ["head"]:
            return
        self._pop_through(len(self._stack) - 1, cause=tag)

    def _close_option(self, tag: str) -> None:
        """``</option>``/``</optgroup>`` close only a current option/optgroup."""
        if self._stack[-1:] == [tag]:
            self._pop_through(len(self._stack) - 1, cause=tag)
        elif tag == "optgroup" and self._stack[-2:] == ["optgroup", "option"]:
            self._pop_through(len(self._stack) - 2, cause=tag)

    def _apply_implied_end(self, tag: str) -> None:
        if self._overflow_depth:
            return
        if tag in {"option", "optgroup"}:
            # An option closes only a current option; an optgroup a current
            # option and then, inside a select, a current optgroup.
            if self._stack[-1:] == ["option"]:
                self._pop_through(len(self._stack) - 1, cause=tag)
            if tag == "optgroup" and self._open["select"] and self._stack[-1:] == ["optgroup"]:
                self._pop_through(len(self._stack) - 1, cause=tag)
            return
        if tag == "table":
            self._close_table_in_table()
        closable = _rules.IMPLIED_END.get(tag)
        if closable is None:
            return
        kind = {"li": "li", "dt": "dt", "dd": "dt"}.get(
            tag, "table" if tag in _rules.TABLE_PART_TAGS else ""
        )
        while True:
            found = [at for name in closable if (at := self._innermost(name)) is not None]
            if not found:
                break
            index = max(found)
            # The search stops at the first boundary above the closable
            # element: a boundary between them keeps the element open.
            if kind:
                stopped = self._boundary_above(index, kind)
            else:
                stopped = self._boundary_above(index, "scope") or self._plain_above(
                    index, frozenset({"button"})
                )
            if stopped:
                break
            self._close_anchor(index)
            self._pop_through(index, cause=tag)
        if kind == "table":
            self._clear_to_table_context(tag)
        if (
            tag in _rules.HEADING_TAGS
            and self._stack[-1:]
            and self._stack[-1] in _rules.HEADING_TAGS
        ):
            # A heading start tag pops a heading only when it is the
            # current node; a heading inside a span inside a hidden
            # heading stays hidden.
            self._pop_through(len(self._stack) - 1, cause=tag)
