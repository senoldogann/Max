import Foundation

/// The owner's drag or fling, from the moment their finger touched the
/// transcript until the scroll comes to rest.
///
/// On iOS the transcript dismisses the keyboard as soon as a drag starts
/// (`.scrollDismissesKeyboard(.immediately)`). The keyboard's fall grows
/// the viewport and may move the offset by its own amount, and the scroll
/// view can report the offset and the inset in separate frames. Judging
/// each frame alone read the finger's few points as the owner leaving the
/// end. Judged from where the drag began, a drag that only dismissed the
/// keyboard keeps the end, and the scroll settles there once it rests.
struct ChatScrollDrag: Equatable {
    /// The geometry as the finger touched down.
    var start: ChatScrollMetrics
    /// Whether the owner read at the end then, with the end in view.
    var startedAtEnd: Bool
}

/// The drag after a scroll phase change: it begins when the owner's finger,
/// fling or wheel takes over, lasts through every owner phase, and ends at
/// rest or when a scroll animates on its own.
func chatScrollDrag(
    _ drag: ChatScrollDrag?, motion: ChatScrollMotion, metrics: ChatScrollMetrics, atBottom: Bool
) -> ChatScrollDrag? {
    guard motion == .owner else { return nil }
    if let drag { return drag }
    return ChatScrollDrag(start: metrics, startedAtEnd: atBottom && chatIsAtBottom(metrics))
}

/// Whether a drag that began at the end left it: a real scroll up, where
/// the end sits further above the viewport's bottom than the viewport grew
/// since the drag began, plus the usual slack. The keyboard's fall grows
/// the viewport, and the scroll view may keep the end at the viewport's
/// bottom as it does, so the content moves by the keyboard's height before
/// the finger moves it at all; a drag shorter than that only dismissed the
/// keyboard. With no keyboard change (a hardware keyboard, the Mac) the
/// rule is the plain `chatIsAtBottom`.
func chatDragLeavesEnd(from start: ChatScrollMetrics, to new: ChatScrollMetrics) -> Bool {
    let viewportGrew = max(0, new.containerHeight - start.containerHeight)
    return chatScrollDistanceFromEnd(new) > viewportGrew + chatScrollEndSlack
}

/// Whether the owner still reads at the end during a drag that began there.
func chatDragKeepsEnd(_ drag: ChatScrollDrag, to new: ChatScrollMetrics) -> Bool {
    drag.startedAtEnd && !chatDragLeavesEnd(from: drag.start, to: new)
}

/// What the transcript remembers between two geometry changes. None of it
/// is a length: nothing measured from the scroll view is written back into
/// the layout it measures.
struct ChatScrollState: Equatable {
    /// Whether the owner reads at the bottom (see `chatReadsAtBottom`).
    var atBottom: Bool
    /// Whether the jump-to-latest circle shows (see `chatShowsJumpToEnd`).
    var showsJumpToEnd: Bool
    /// Whether the transcript is animating to its end itself.
    var scrollingToEnd: Bool
}

/// The state a chat opens, switches or comes back with: at its end.
let chatScrollStateAtEnd = ChatScrollState(atBottom: true, showsJumpToEnd: false, scrollingToEnd: false)

/// One geometry change's outcome: the state after it, and whether the
/// transcript scrolls its end back into view.
struct ChatScrollStep: Equatable {
    var state: ChatScrollState
    var scrollsToEnd: Bool
}

/// The whole decision for one geometry change. The same geometry fed twice
/// gives the same state, so the view writes state only when it changed, and
/// a step that scrolls aims at the content's end, where the next step finds
/// the end in view and scrolls no more.
func chatScrollStep(
    from old: ChatScrollMetrics, to new: ChatScrollMetrics, state: ChatScrollState, motion: ChatScrollMotion,
    drag: ChatScrollDrag?, restingMovesMayBeOwner: Bool
) -> ChatScrollStep {
    let driver = chatScrollDriver(motion, scrollingToEnd: state.scrollingToEnd)
    let scrollsToEnd = chatScrollKeepsEndInView(
        from: old, to: new, wasAtBottom: state.atBottom, driver: driver,
        restingMovesMayBeOwner: restingMovesMayBeOwner
    )
    let next = ChatScrollState(
        atBottom: chatReadsAtBottom(
            from: old, to: new, wasAtBottom: state.atBottom, driver: driver, drag: drag,
            restingMovesMayBeOwner: restingMovesMayBeOwner
        ),
        showsJumpToEnd: chatShowsJumpToEnd(new, isShowing: state.showsJumpToEnd),
        scrollingToEnd: state.scrollingToEnd && !chatIsAtBottom(new)
    )
    return ChatScrollStep(state: next, scrollsToEnd: scrollsToEnd)
}
