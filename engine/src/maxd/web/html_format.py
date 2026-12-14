"""The active-formatting rules behind the page reader (``maxd.web.text``).

Formatting elements popped by anything but their own end tag stay on a
popped list, as they stay in the tree builder's active formatting list: a
hidden one hides later text through its reconstructed clone until its own
end tag consumes it or the marker it was opened inside is popped, and a
later end tag of the same name consumes the popped one before it closes
an older open one, as the adoption agency picks the most recent. A second
``nobr`` or ``a`` start tag closes the first. Where the adoption agency
would move nodes around, this keeps the stack order and removes only the
formatting element, which reads the same for what is hidden.
"""

from maxd.web.html_stack import Popped, StackMixin


class FormatMixin(StackMixin):
    """Active-formatting state and rules. Mixed into the reader over the stack."""

    def _init_stack(self) -> None:
        super()._init_stack()
        self._popped: list[Popped] = []
        self._popped_by_name: dict[str, list[Popped]] = {}
        self._popped_hidden = 0

    def _popped_hidden_count(self) -> int:
        return self._popped_hidden

    def _add_popped(self, at: int, name: str) -> None:
        entry = Popped(
            name=name,
            hidden=self._hidden_format[at],
            depth=self._marker_depths[at],
            seq=self._format_seq[at],
        )
        self._popped.append(entry)
        self._popped_by_name.setdefault(name, []).append(entry)
        if entry.hidden:
            self._popped_hidden += 1

    def _kill_popped(self, entry: Popped) -> None:
        if entry.alive:
            entry.alive = False
            if entry.hidden:
                self._popped_hidden -= 1

    def _clear_popped_to_marker(self) -> None:
        # Popped formatting opened inside a marker that has now closed is
        # not reconstructed outside it. Entries are appended in stack
        # order, so the ones a marker clear removes are a suffix.
        while self._popped and self._popped[-1].depth > self._marker_depth:
            self._kill_popped(self._popped.pop())

    def _last_popped(self, name: str) -> Popped | None:
        entries = self._popped_by_name.get(name, [])
        while entries and not entries[-1].alive:
            entries.pop()
        return entries[-1] if entries else None

    def _remove_formatting(self, index: int) -> None:
        """Remove a formatting element from the stack, leaving its inside open.

        A block inside a hidden anchor is no longer inside the anchor, and
        a hidden block inside a visible anchor stays hidden. The entry is
        left as a tombstone so no index moves.
        """
        name = self._stack[index]
        self._stack[index] = ""
        self._open[name] -= 1
        self._positions[name].pop()
        self._skip_depth -= self._skip_flags[index]
        self._skip_flags[index] = 0
        self._format_seq[index] = 0
        if self._main_at == index:
            self._main_at = None
        if self._anchor_at == index:
            self._anchor_at = None
            self._anchor = None
            self._anchor_words = False

    def _formatting_end(self, tag: str, index: int | None) -> int | None:
        """Where a formatting end tag pops to, or ``None`` when it is spent.

        The most recent formatting element of the name, open or popped, is
        the one the end tag acts on: a popped one is consumed and nothing
        closes. An open one with a special element inside it is removed
        from the stack, leaving the special element open.
        """
        popped = self._last_popped(tag)
        open_seq = self._format_seq[index] if index is not None else 0
        if popped is not None and popped.seq > open_seq:
            self._kill_popped(popped)
            return None
        if index is None or self._boundary_above(index, "scope"):
            return None
        if self._special_at and self._special_at[-1] > index:
            if not self._skipping() or index == self._skip_root():
                self._close_anchor(index)
            self._remove_formatting(index)
            return None
        return index

    def _formatting_start(self, tag: str) -> None:
        """A second ``nobr`` or ``a`` closes the first, as a browser does."""
        if tag not in {"nobr", "a"} or self._overflow_depth:
            return
        index = self._innermost(tag)
        if index is not None and self._namespace[index] != "html":
            index = None
        if tag == "nobr":
            if index is None or self._boundary_above(index, "scope"):
                return
            if self._plain_above(index, frozenset({"button"})):
                return
        else:
            # An anchor is closed only within the same marker: one opened
            # before a button or a cell is not the new anchor's to close.
            popped = self._last_popped("a")
            while popped is not None and popped.depth == self._marker_depth:
                self._kill_popped(popped)
                popped = self._last_popped("a")
            if index is None or self._marker_depths[index] != self._marker_depth:
                return
        self._close_anchor(index)
        if self._special_at and self._special_at[-1] > index:
            self._remove_formatting(index)
        else:
            self._pop_through(index, cause=tag)
