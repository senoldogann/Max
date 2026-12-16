import Foundation

/// The owner's drag or fling, from the moment their finger touched the
/// transcript until the scroll comes to rest.
///
/// On iOS the transcript dismisses the keyboard as soon as a drag starts
/// (`.scrollDismissesKeyboard(.immediately)`). The keyboard's fall grows
/// the viewport and may move the offset by its own amount, and the scroll
/// view can report the offset and the inset in separate frames. Judging
/// each frame alone read the finger's few points as the owner leaving the
/// end. The drag is judged once more as the scroll rests, from where it
/// began and the smallest viewport it saw, so a drag that only dismissed
/// the keyboard keeps the end, and the scroll settles there.
struct ChatScrollDrag: Equatable {
    /// The geometry as the finger touched down.
    var start: ChatScrollMetrics
    /// Whether the owner read at the end then, with the end in view.
    var startedAtEnd: Bool
    /// The smallest viewport seen since the drag began: with the keyboard
    /// still up. A drag that begins while the inset is already moving
    /// still measures the keyboard's whole fall from it.
    var smallestViewport: Double
    /// The largest bottom inset seen since the drag began. iOS reports the
    /// keyboard's fall as a shorter bottom inset in some builds and as a
    /// taller viewport in others; the drag takes the larger of the two
    /// growths as its room, never their sum.
    var largestBottomInset: Double

    init(start: ChatScrollMetrics, startedAtEnd: Bool) {
        self.start = start
        self.startedAtEnd = startedAtEnd
        smallestViewport = start.containerHeight
        largestBottomInset = start.bottomInset
    }
}

/// The geometry a drag starts from: the last one at rest, which is the last
/// frame before the finger came down. A phase reported only after the
/// keyboard began its fall must not become the drag's start, or the fall's
/// room is lost and a dismiss drag reads as leaving the end (task 318).
func chatDragStart(
    resting: ChatScrollMetrics?, last: ChatScrollMetrics?, reported: ChatScrollMetrics
) -> ChatScrollMetrics {
    resting ?? last ?? reported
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

/// The drag after one geometry change under the owner's finger: it
/// remembers the smallest viewport and the largest bottom inset, so the
/// keyboard's whole fall counts whichever way iOS reports it. Nothing
/// changes when neither moved further.
func chatScrollDragFollowing(_ drag: ChatScrollDrag?, to metrics: ChatScrollMetrics) -> ChatScrollDrag? {
    guard var drag else { return nil }
    if metrics.containerHeight < drag.smallestViewport {
        drag.smallestViewport = metrics.containerHeight
    }
    if metrics.bottomInset > drag.largestBottomInset {
        drag.largestBottomInset = metrics.bottomInset
    }
    return drag
}

/// Whether a drag that began at the end left it: a real scroll up, where
/// the end sits further below the viewport's bottom than the viewport grew
/// since the drag began, plus the usual slack. The keyboard's fall grows
/// the viewport, and the scroll view may keep the end at the viewport's
/// bottom as it does, so the content moves by the keyboard's height before
/// the finger moves it at all; a drag shorter than that only dismissed the
/// keyboard. With no keyboard change (a hardware keyboard, the Mac) the
/// rule is the plain `chatIsAtBottom`.
func chatDragLeavesEnd(from start: ChatScrollMetrics, to new: ChatScrollMetrics) -> Bool {
    chatDragLeavesEnd(smallestViewport: start.containerHeight, largestBottomInset: start.bottomInset, to: new)
}

/// The room the keyboard's fall made for the content: the viewport grew, or
/// the bottom inset shrank by as much. iOS 26 reports a keyboard dismissal
/// through `contentInsets.bottom` in some builds and as a taller viewport in
/// others, so the drag takes the larger of the two and never their sum (a
/// build that changes both would otherwise count the keyboard twice).
func chatKeyboardRoom(smallestViewport: Double, largestBottomInset: Double, to new: ChatScrollMetrics) -> Double {
    let viewportGrew = max(0, new.containerHeight - smallestViewport)
    let insetFell = max(0, largestBottomInset - new.bottomInset)
    return max(viewportGrew, insetFell)
}

func chatDragLeavesEnd(smallestViewport: Double, largestBottomInset: Double, to new: ChatScrollMetrics) -> Bool {
    let room = chatKeyboardRoom(smallestViewport: smallestViewport, largestBottomInset: largestBottomInset, to: new)
    return chatScrollDistanceFromEnd(new) > room + chatScrollEndSlack
}

func chatDragLeavesEnd(smallestViewport: Double, to new: ChatScrollMetrics) -> Bool {
    chatDragLeavesEnd(smallestViewport: smallestViewport, largestBottomInset: 0, to: new)
}

/// Whether the owner still reads at the end during a drag that began there.
/// The drag first takes this frame's viewport and inset, so a frame that
/// reports the keyboard's fall late still measures the whole fall.
func chatDragKeepsEnd(_ drag: ChatScrollDrag, to new: ChatScrollMetrics) -> Bool {
    guard drag.startedAtEnd else { return false }
    let smallestViewport = min(drag.smallestViewport, new.containerHeight)
    let largestBottomInset = max(drag.largestBottomInset, new.bottomInset)
    return !chatDragLeavesEnd(smallestViewport: smallestViewport, largestBottomInset: largestBottomInset, to: new)
}

/// What the transcript remembers between two callbacks. None of it is a
/// length, and none of it is read while the view's body or layout runs:
/// the view keeps it in a reference it never observes (`ChatScrollTracker`),
/// and copies out only the jump circle and the size-change anchor.
struct ChatScrollState: Equatable {
    /// Whether the owner reads at the bottom (see `chatReadsAtBottom`).
    var atBottom: Bool
    /// Whether the jump-to-latest circle shows (see `chatShowsJumpToEnd`).
    var showsJumpToEnd: Bool
    /// Whether the transcript is animating to its end itself.
    var scrollingToEnd: Bool
    /// How many times geometry alone scrolled the transcript to its end
    /// since the end was last in view, the scroll last changed phase or
    /// the tail last moved (see `chatScrollSelfScrollLimit`).
    var selfScrolls: Int
}

/// The state a chat opens, switches or comes back with: at its end.
let chatScrollStateAtEnd = ChatScrollState(atBottom: true, showsJumpToEnd: false, scrollingToEnd: false, selfScrolls: 0)

/// How many scrolls to the end geometry alone may start before the end is
/// in view again. A scroll to the end makes lazy rows near the end take
/// their real heights, which moves the end, which asked for another scroll:
/// with rows whose estimate and real height disagree (the largest text
/// size, a reply popping in) that never converged, and the transcript
/// re-ran every frame and froze the app. A few are enough for rows to
/// measure; the next phase change, tail change or tap starts over.
let chatScrollSelfScrollLimit = 3

/// One geometry change's outcome: the state after it, and whether the
/// transcript scrolls its end back into view.
struct ChatScrollStep: Equatable {
    var state: ChatScrollState
    var scrollsToEnd: Bool
}

/// The whole decision for one geometry change. The same geometry fed twice
/// gives the same state, so the view writes state only when it changed, and
/// a step that scrolls aims at the content's end, where the next step finds
/// the end in view and scrolls no more. A run of steps that never finds the
/// end stops scrolling after `chatScrollSelfScrollLimit`.
func chatScrollStep(
    from old: ChatScrollMetrics, to new: ChatScrollMetrics, state: ChatScrollState, motion: ChatScrollMotion,
    drag: ChatScrollDrag?, restingMovesMayBeOwner: Bool
) -> ChatScrollStep {
    let driver = chatScrollDriver(motion, scrollingToEnd: state.scrollingToEnd)
    let keepsEnd = chatScrollKeepsEndInView(
        from: old, to: new, wasAtBottom: state.atBottom, driver: driver,
        restingMovesMayBeOwner: restingMovesMayBeOwner
    )
    let scrollsToEnd = keepsEnd && state.selfScrolls < chatScrollSelfScrollLimit
    // Past the end at rest, the owner sees nothing: they read at the end
    // again, and the end is not in view until a scroll lands there.
    let restsPastEnd = driver == .atRest && chatScrollRestsPastEnd(new)
    let endInView = chatIsAtBottom(new) && !restsPastEnd
    let reads = chatReadsAtBottom(
        from: old, to: new, wasAtBottom: state.atBottom, driver: driver, drag: drag,
        restingMovesMayBeOwner: restingMovesMayBeOwner
    )
    let next = ChatScrollState(
        atBottom: reads || restsPastEnd,
        showsJumpToEnd: chatShowsJumpToEnd(new, isShowing: state.showsJumpToEnd),
        scrollingToEnd: state.scrollingToEnd && !endInView,
        selfScrolls: endInView ? 0 : state.selfScrolls + (scrollsToEnd ? 1 : 0)
    )
    return ChatScrollStep(state: next, scrollsToEnd: scrollsToEnd)
}

/// One scroll phase change's outcome. The owner taking over ends the
/// transcript's own glide; a scroll coming to rest decides once more where
/// the owner reads (a drag that began at the end is judged from its start,
/// an offset left past the content's end lands there) and settles at the
/// end when the owner reads there. A scroll animating on its own changes
/// nothing.
func chatScrollPhaseStep(
    state: ChatScrollState, drag: ChatScrollDrag?, motion: ChatScrollMotion, metrics: ChatScrollMetrics
) -> ChatScrollStep {
    switch motion {
    case .animating:
        return ChatScrollStep(state: state, scrollsToEnd: false)
    case .owner:
        var next = state
        next.scrollingToEnd = false
        next.selfScrolls = 0
        return ChatScrollStep(state: next, scrollsToEnd: false)
    case .idle:
        var next = state
        next.scrollingToEnd = false
        next.selfScrolls = 0
        if chatScrollRestsPastEnd(metrics) {
            next.atBottom = true
        } else if let drag, drag.startedAtEnd {
            next.atBottom = chatDragKeepsEnd(drag, to: metrics)
        }
        return ChatScrollStep(state: next, scrollsToEnd: chatScrollSettlesAtEnd(metrics, atBottom: next.atBottom))
    }
}

/// Whether a scroll to the end asked for by a callback still applies when
/// it runs, a moment later, with the newest geometry: only at rest, never
/// mid-glide, and only while the end is still out of view.
func chatScrollSettlesNow(_ state: ChatScrollState, motion: ChatScrollMotion, metrics: ChatScrollMetrics) -> Bool {
    motion == .idle && !state.scrollingToEnd && chatScrollSettlesAtEnd(metrics, atBottom: state.atBottom)
}

/// The size-change anchor once the scroll rests: the anchor for where the
/// owner reads, or nil when it is already that one. The layout reads the
/// anchor, so it never changes from the layout's own geometry callback nor
/// under the owner's finger: SwiftUI realigns the content to a new anchor,
/// which moved the geometry that flipped it back.
func chatScrollAnchorUpdate(
    _ current: ChatScrollSizeChangeAnchor, state: ChatScrollState, motion: ChatScrollMotion
) -> ChatScrollSizeChangeAnchor? {
    guard motion == .idle else { return nil }
    let wanted = chatScrollSizeChangeAnchor(atBottom: state.atBottom)
    return wanted == current ? nil : wanted
}
