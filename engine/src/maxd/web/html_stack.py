"""The open-element stack behind the page reader (``maxd.web.text``).

One stack holds every open non-void element up to a depth cap; indices into
it mark where the skipped region and the main region start and which element
is the title, the open anchor or the open ``pre``. Skipping and in-main are
derived from those indices, so a region ends exactly when its element is
popped, however that happens: its own or an ancestor's end tag, or an
implied end tag. Past the cap, elements are counted instead of stacked, so
a hostile page costs linear time.
"""

from collections import Counter

from maxd.web import html_rules as _rules


def _is_integration(name: str, state: str | None, annotation_integration: bool) -> bool:
    """Whether ``name`` is an integration point inside ``state`` foreign content."""
    if state == "svg":
        return name in {"foreignobject", "desc", "title"}
    if state == "math":
        return name in {"mi", "mo", "mn", "ms", "mtext"} or (
            name == "annotation-xml" and annotation_integration
        )
    return False


class StackMixin:
    """Stack state and the tree-builder rules that pop it. Mixed into the reader."""

    def _init_stack(self) -> None:
        self._stack: list[str] = []
        self._open: Counter[str] = Counter()
        self._overflow: Counter[str] = Counter()
        self._overflow_depth = 0
        self._overflow_skip = 0
        self._skip_at: int | None = None
        self._main_at: int | None = None
        self._title_at: int | None = None
        self._anchor_at: int | None = None
        self._pre_at: int | None = None
        self._hidden_formatting: set[int] = set()
        self._integration_at: set[int] = set()
        self._hide_rest = False
        self._plaintext = False
        self._suppress_cdata = False

    def _close_anchor(self, index: int) -> None:
        raise NotImplementedError

    def _skipping(self) -> bool:
        return self._hide_rest or self._skip_at is not None or self._overflow_skip > 0

    def _push(
        self, tag: str, *, skip: bool, hidden_formatting: bool, integration: bool = False
    ) -> int | None:
        """Push ``tag``, or count it past the depth cap; ``None`` when counted or void."""
        if tag in _rules.VOID_TAGS and self._foreign_root() is None:
            return None
        if len(self._stack) >= _rules.MAX_DEPTH:
            self._overflow[tag] += 1
            self._overflow_depth += 1
            if skip:
                self._overflow_skip += 1
            return None
        self._stack.append(tag)
        self._open[tag] += 1
        index = len(self._stack) - 1
        if hidden_formatting:
            self._hidden_formatting.add(index)
        if integration:
            self._integration_at.add(index)
        return index

    def _close_overflow(self, tag: str) -> None:
        """An end tag past the depth cap closes a counted element, never a stacked one."""
        if not self._overflow[tag]:
            return
        self._overflow[tag] -= 1
        self._overflow_depth -= 1
        if not self._overflow_depth:
            self._overflow_skip = 0

    def _innermost(self, tag: str) -> int | None:
        if not self._open[tag]:
            return None
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index] == tag:
                return index
        return None

    def _any_above(self, index: int, tags: frozenset[str]) -> bool:
        return any(self._stack[above] in tags for above in range(index + 1, len(self._stack)))

    def _is_scope_boundary(self, index: int, tags: frozenset[str]) -> bool:
        """Whether the element at ``index`` ends a scope for ``tags``.

        Foreign integration elements are boundaries only in their own
        namespace: a ``foreignObject`` outside ``svg`` is an unknown HTML
        element and stops nothing.
        """
        name = self._stack[index]
        if name not in tags:
            return False
        if name not in _rules.INTEGRATION_TAGS:
            return True
        state: str | None = None
        for at, open_name in enumerate(self._stack[:index]):
            if open_name in {"svg", "math"}:
                state = open_name
            elif _is_integration(open_name, state, at in self._integration_at):
                state = None
        return _is_integration(name, state, index in self._integration_at)

    def _any_boundary_above(self, index: int, tags: frozenset[str]) -> bool:
        return any(
            self._is_scope_boundary(above, tags) for above in range(index + 1, len(self._stack))
        )

    def _pop_through(self, index: int, *, cause: str) -> None:
        for above in range(index, len(self._stack)):
            self._open[self._stack[above]] -= 1
            if above in self._hidden_formatting and self._stack[above] != cause:
                # A hidden formatting element popped by a block end tag is
                # reconstructed around later text; hide the rest instead.
                self._hide_rest = True
        del self._stack[index:]
        self._hidden_formatting = {at for at in self._hidden_formatting if at < index}
        self._integration_at = {at for at in self._integration_at if at < index}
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
        if candidate is not None and "template" not in self._stack[candidate:]:
            self._pop_through(candidate, cause=tag)

    def _foreign_root(self) -> int | None:
        """The outermost ``svg``/``math`` open outside an integration point, if any.

        ``foreignObject``/``desc``/``title`` are integration points only in
        SVG, and the MathML text elements only in MathML.
        """
        candidate: int | None = None
        state: str | None = None
        for index, name in enumerate(self._stack):
            if name in {"svg", "math"}:
                if state not in {"svg", "math"}:
                    candidate = index
                state = name
            elif _is_integration(name, state, index in self._integration_at):
                state = None
                candidate = None
        return candidate if state in {"svg", "math"} else None

    def _in_table_context(self) -> bool:
        """Whether a table is open with no cell or caption open inside it."""
        table = self._innermost("table")
        if table is None:
            return False
        return not any(name in {"td", "th", "caption"} for name in self._stack[table + 1 :])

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
            # option and then a current optgroup.
            if self._stack[-1:] == ["option"]:
                self._pop_through(len(self._stack) - 1, cause=tag)
            if tag == "optgroup" and self._stack[-1:] == ["optgroup"]:
                self._pop_through(len(self._stack) - 1, cause=tag)
            return
        closable = _rules.IMPLIED_END.get(tag)
        if closable is None:
            return
        stop = _rules.IMPLIED_STOP.get(tag, _rules.SCOPE_BOUNDARIES | {"button"}) - closable
        while any(self._open[name] for name in closable):
            for index in range(len(self._stack) - 1, -1, -1):
                name = self._stack[index]
                if name in closable:
                    self._close_anchor(index)
                    self._pop_through(index, cause=tag)
                    break
                if self._is_scope_boundary(index, stop):
                    return
            else:
                return
        if (
            tag in _rules.HEADING_TAGS
            and self._stack[-1:]
            and self._stack[-1] in _rules.HEADING_TAGS
        ):
            # A heading start tag pops a heading only when it is the
            # current node; a heading inside a span inside a hidden
            # heading stays hidden.
            self._pop_through(len(self._stack) - 1, cause=tag)
