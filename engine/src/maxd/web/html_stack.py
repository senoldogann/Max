"""The open-element stack behind the page reader (``maxd.web.text``).

One stack holds every open non-void element up to a depth cap; indices into
it mark where the main region starts and which element is the title, the
open anchor or the open ``pre``, and a flag per entry says whether that
element itself is furniture, so the skipped region is wherever a flagged
ancestor is open and ends exactly when it is popped, however that happens.
Past the cap, elements are counted instead of stacked, so a hostile page
costs linear time; active-formatting rules are in ``html_format``.

Each entry stores its namespace and integration flag, decided when it is
pushed, and index lists hold the open boundary and special elements, so
every per-tag question is a list-end comparison, never a stack walk.
"""

from collections import Counter, deque
from dataclasses import dataclass

from maxd.web import html_rules as _rules


@dataclass
class Popped:
    """A formatting element popped by something other than its own end tag."""

    name: str
    hidden: bool
    depth: int
    seq: int
    alive: bool = True


class StackMixin:
    """Stack state and the tree-builder rules that pop it. Mixed into the reader."""

    def _init_stack(self) -> None:
        self._stack: list[str] = []
        self._namespace: list[str] = []
        self._integration: list[bool] = []
        self._skip_flags: list[int] = []
        self._format_seq: list[int] = []
        self._hidden_format: list[bool] = []
        self._marker_depths: list[int] = []
        self._details_state: list[int] = []
        self._positions: dict[str, list[int]] = {}
        self._boundaries: dict[str, list[int]] = {kind: [] for kind in _rules.BOUNDARY_KINDS}
        self._special_at: list[int] = []
        self._foreign_roots: list[int] = []
        self._html_at: list[int] = []
        self._html_by_name: dict[str, list[int]] = {name: [] for name in _rules.HTML_INDEXED}
        self._markers_at: deque[int] = deque()
        self._skip_depth: int = 0
        self._marker_depth = 0
        self._seq = 0
        self._open: Counter[str] = Counter()
        self._overflow: Counter[str] = Counter()
        self._overflow_depth = 0
        self._overflow_skip = 0
        self._main_at: int | None = None
        self._title_at: int | None = None
        self._anchor_at: int | None = None
        self._anchor: str | None = None
        self._anchor_words = False
        self._pre_at: int | None = None
        self._hide_rest = False
        self._plaintext = False
        self._suppress_cdata = False

    def _close_anchor(self, index: int) -> None:
        raise NotImplementedError

    def _add_popped(self, at: int, name: str) -> None:
        raise NotImplementedError

    def _kill_popped(self, entry: Popped) -> None:
        raise NotImplementedError

    def _popped_hidden_count(self) -> int:
        raise NotImplementedError

    def _skip_root(self) -> int | None:
        """The outermost open furniture element, if any."""
        markers = self._markers_at
        while markers and (markers[0] >= len(self._stack) or self._skip_flags[markers[0]] != 1):
            markers.popleft()
        return markers[0] if markers else None

    def _skipping(self) -> bool:
        return (
            self._hide_rest
            or self._skip_depth > 0
            or self._overflow_skip > 0
            or self._popped_hidden_count() > 0
        )

    def _context(self) -> str:
        """The namespace a child of the current node is inserted in."""
        if not self._stack or self._integration[-1]:
            return "html"
        return self._namespace[-1]

    def _foreign_root(self) -> int | None:
        """The outermost ``svg``/``math`` of the foreign content we are in, if any."""
        if self._context() == "html":
            return None
        return self._foreign_roots[-1]

    def _push(
        self,
        tag: str,
        *,
        skip: bool,
        reveal: bool,
        hidden_formatting: bool,
        annotation_html: bool,
    ) -> int | None:
        """Push ``tag``, or count it past the depth cap; ``None`` when counted or void.

        ``skip`` says this element itself is furniture, ``reveal`` that it
        is the summary of a closed details, ``annotation_html`` the
        ``annotation-xml`` encoding flag.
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
        kind = -1 if reveal else 1 if skip else 0
        self._skip_flags.append(kind)
        formatting = namespace == "html" and tag in _rules.FORMATTING_TAGS
        self._seq += 1 if formatting else 0
        self._format_seq.append(self._seq if formatting else 0)
        self._hidden_format.append(hidden_formatting and namespace == "html")
        self._marker_depths.append(self._marker_depth)
        self._details_state.append(0)
        self._positions.setdefault(tag, []).append(index)
        self._open[tag] += 1
        if kind:
            self._markers_at.append(index)
            self._skip_depth += kind
        if context == "html" and namespace != "html":
            self._foreign_roots.append(index)
        if namespace == "html":
            self._html_at.append(index)
            if tag in self._html_by_name:
                self._html_by_name[tag].append(index)
            if tag in _rules.MARKER_TAGS:
                self._marker_depth += 1
        special = (
            _rules.SPECIAL_TAGS
            if namespace == "html"
            else _rules.SVG_SPECIAL_TAGS
            if namespace == "svg"
            else _rules.MATH_SPECIAL_TAGS
        )
        if tag in special:
            self._special_at.append(index)
        self._record_boundaries(tag, namespace, integration, index)
        return index

    def _record_boundaries(self, tag: str, namespace: str, integration: bool, index: int) -> None:
        """File ``index`` under each scope kind this element is a boundary for.

        A scope boundary is an HTML element of the scope list, a foreign
        integration point, or a MathML ``annotation-xml`` either way.
        """
        foreign_boundary = integration or (tag == "annotation-xml" and namespace == "math")
        if (namespace == "html" and tag in _rules.SCOPE_BOUNDARIES) or foreign_boundary:
            self._boundaries["scope"].append(index)
        if tag in _rules.TABLE_SCOPE_BOUNDARIES and namespace == "html":
            self._boundaries["table"].append(index)
        for kind in ("li", "dt"):
            if namespace == "html":
                stopped = tag in _rules.IMPLIED_STOP[kind] and tag not in _rules.INTEGRATION_TAGS
            else:
                stopped = foreign_boundary or tag in {"svg", "math"}
            if stopped:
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
        """The innermost open HTML element named ``tag``."""
        indices = self._html_by_name[tag]
        return indices[-1] if indices else None

    def _boundary_above(self, index: int, kind: str) -> bool:
        """Whether a boundary element of scope ``kind`` is open above ``index``."""
        boundaries = self._boundaries[kind]
        return bool(boundaries) and boundaries[-1] > index

    def _plain_above(self, index: int, tags: frozenset[str]) -> bool:
        """Whether an HTML element named in ``tags`` is open above ``index``."""
        return any((at := self._innermost_html(tag)) is not None and at > index for tag in tags)

    def _pop_through(self, index: int, *, cause: str) -> None:
        for at in range(len(self._stack) - 1, index - 1, -1):
            name = self._stack[at]
            if not name:
                continue  # removed by the adoption agency earlier
            self._open[name] -= 1
            self._positions[name].pop()
            self._skip_depth -= self._skip_flags[at]
            if self._namespace[at] == "html" and name in _rules.MARKER_TAGS:
                self._marker_depth -= 1
            if self._format_seq[at] and name != cause:
                self._add_popped(at, name)
        for entries in (
            self._stack,
            self._namespace,
            self._integration,
            self._skip_flags,
            self._format_seq,
            self._hidden_format,
            self._marker_depths,
            self._details_state,
        ):
            del entries[index:]
        while self._markers_at and self._markers_at[-1] >= index:
            self._markers_at.pop()
        for boundaries in self._boundaries.values():
            while boundaries and boundaries[-1] >= index:
                boundaries.pop()
        for indices in self._html_by_name.values():
            while indices and indices[-1] >= index:
                indices.pop()
        for indices in (self._special_at, self._foreign_roots, self._html_at):
            while indices and indices[-1] >= index:
                indices.pop()
        self._clear_popped_to_marker()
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

    def _clear_popped_to_marker(self) -> None:
        raise NotImplementedError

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
            # Pop until an HTML element or integration point is the parent.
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

        Anything open above the innermost table context was foster-parented
        out of the table, so it does not contain the new part.
        """
        names = (
            _rules.ROW_CONTEXT
            if tag in {"td", "th"}
            else _rules.SECTION_CONTEXT
            if tag == "tr"
            else ("table",)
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

        In a cell, caption or template a nested table stays nested.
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
            if (
                tag == "optgroup"
                and self._innermost_html("select") is not None
                and self._stack[-1:] == ["optgroup"]
            ):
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
            # A heading start tag pops a heading only as the current node.
            self._pop_through(len(self._stack) - 1, cause=tag)
