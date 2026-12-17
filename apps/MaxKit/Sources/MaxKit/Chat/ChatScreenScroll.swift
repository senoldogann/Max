import SwiftUI

/// The transcript's scroll callbacks: they copy SwiftUI's geometry and
/// phase into the pure decisions of `ChatScrollAnchor.swift` and
/// `ChatScrollFollow.swift`, and carry out what those decide.
///
/// Nothing here writes view state the layout reads while the layout runs.
/// The bookkeeping lives in `ChatScrollTracker`, which the view never
/// observes; the jump circle is written only when it flips; the size-change
/// anchor and every scroll a geometry or phase callback asks for run on the
/// next main-actor turn, the anchor only at rest.
extension ChatScreen {
    /// One change of the transcript's geometry: where the owner reads, the
    /// jump circle, and the end kept above the composer. The keyboard
    /// rising, the composer growing and rows, cards or the live card taking
    /// their real heights all keep an owner reading at the bottom there,
    /// through this one rule. Only the circle is view state, written when it
    /// flips; a scroll runs on the next turn (`scheduleTurn`).
    func followGeometry(from old: ChatScrollMetrics, to new: ChatScrollMetrics, proxy: ScrollViewProxy) {
        tracker.metrics = new
        if tracker.motion == .owner {
            tracker.drag = chatScrollDragFollowing(tracker.drag, to: new)
        }
        let step = chatScrollStep(
            from: old, to: new, state: tracker.state, motion: tracker.motion, drag: tracker.drag,
            restingMovesMayBeOwner: chatScrollRestingMovesMayBeOwner
        )
        tracker.state = step.state
        if tracker.motion == .idle {
            tracker.restMetrics = new
        }
        // No withAnimation here: an animated transaction from a geometry
        // callback animates the whole transcript, not just the circle.
        if showsJumpToEnd != step.state.showsJumpToEnd {
            showsJumpToEnd = step.state.showsJumpToEnd
        }
        scheduleTurn(proxy, scrolls: step.scrollsToEnd)
    }

    /// The owner touching the transcript starts a drag and ends the
    /// transcript's own scroll; a scroll coming to rest decides where the
    /// owner reads and lands at the end when they read there, or when the
    /// offset was left past the content's end.
    func scrollPhaseChanged(to phase: ScrollPhase, metrics: ChatScrollMetrics, proxy: ScrollViewProxy) {
        let motion = ChatScrollMotion(phase)
        guard motion != tracker.motion else { return }
        if motion == .owner {
            tracker.partScrollMessageID = nil
        }
        let step = chatScrollPhaseStep(state: tracker.state, drag: tracker.drag, motion: motion, metrics: metrics)
        // A drag starts from the last geometry at rest, before the finger
        // came down and before the keyboard began to fall.
        tracker.drag = chatScrollDrag(
            tracker.drag, motion: motion,
            metrics: chatDragStart(resting: tracker.restMetrics, last: tracker.metrics, reported: metrics),
            atBottom: tracker.state.atBottom
        )
        tracker.motion = motion
        if motion == .idle {
            tracker.restMetrics = metrics
        }
        tracker.state = step.state
        scheduleTurn(proxy, scrolls: step.scrollsToEnd)
    }

    /// Runs what a callback asked for on the next main-actor turn, once
    /// however many callbacks ask, and never inside the update or layout
    /// pass that reported the geometry: a scroll or an anchor written there
    /// moved the geometry again in the same pass, without end.
    func scheduleTurn(_ proxy: ScrollViewProxy, scrolls: Bool) {
        if scrolls {
            tracker.scrollPending = true
        }
        let anchorChanges = chatScrollAnchorUpdate(sizeChangeAnchor, state: tracker.state, motion: tracker.motion) != nil
        guard tracker.scrollPending || anchorChanges, !tracker.turnScheduled else { return }
        tracker.turnScheduled = true
        Task { @MainActor in runTurn(proxy) }
    }

    /// The anchor follows where the owner reads once the scroll rests, and
    /// a pending scroll to the end runs if the newest geometry still needs it.
    func runTurn(_ proxy: ScrollViewProxy) {
        tracker.turnScheduled = false
        if let anchor = chatScrollAnchorUpdate(sizeChangeAnchor, state: tracker.state, motion: tracker.motion) {
            sizeChangeAnchor = anchor
        }
        let scrolls = tracker.scrollPending
        tracker.scrollPending = false
        if scrolls, let metrics = tracker.metrics,
            chatScrollSettlesNow(tracker.state, motion: tracker.motion, metrics: metrics)
        {
            scrollToEnd(proxy, animated: false)
        }
    }

    /// The jump circle: the owner reads at the bottom from the tap on, so
    /// rows measuring on the way keep the end in view instead of the row
    /// the owner was reading.
    func jumpToEnd(_ proxy: ScrollViewProxy) {
        tracker.partScrollMessageID = nil
        tracker.state.atBottom = true
        tracker.state.selfScrolls = 0
        if sizeChangeAnchor != .bottom {
            sizeChangeAnchor = .bottom
        }
        scrollToEnd(proxy, animated: !reduceMotion)
    }

    /// A chat opened or came back: where its waiting ask names,
    /// else at its end.
    func land(_ proxy: ScrollViewProxy) {
        if session.scrollIntent != nil {
            applyScrollIntent(proxy)
        } else {
            landAtEnd(proxy)
        }
    }

    /// Carries out the last open's one-shot ask (tasks 567, 951)
    /// and consumes it, so coming back to the chat later lands at
    /// its end again and a refresh never replays it: a named
    /// message, or the end a library target resolved to.
    func applyScrollIntent(_ proxy: ScrollViewProxy) {
        guard let intent = session.scrollIntent else { return }
        session.scrollIntent = nil
        switch intent {
        case .message(let id): scrollToMessage(id, proxy)
        case .end: landAtEnd(proxy)
        }
    }

    /// Scrolls to one named message. The owner reads there, not
    /// at the bottom: the jump circle and the size-change anchor
    /// follow that, so rows measuring afterwards never yank the
    /// transcript to its end.
    func scrollToMessage(_ id: UUID, _ proxy: ScrollViewProxy) {
        tracker.state.atBottom = false
        tracker.scrollPending = false
        if showsJumpToEnd {
            showsJumpToEnd = false
        }
        if sizeChangeAnchor != .top {
            sizeChangeAnchor = .top
        }
        if reduceMotion {
            proxy.scrollTo(ChatTimelineRow.ID.message(id), anchor: .top)
        } else {
            withAnimation { proxy.scrollTo(ChatTimelineRow.ID.message(id), anchor: .top) }
        }
    }

    /// A chat opened or came back: the owner reads at its end again, so the
    /// rows measuring their real heights afterwards keep the end in view.
    func landAtEnd(_ proxy: ScrollViewProxy) {
        tracker.partScrollMessageID = nil
        tracker.state = chatScrollStateAtEnd
        if showsJumpToEnd {
            showsJumpToEnd = false
        }
        if sizeChangeAnchor != .bottom {
            sizeChangeAnchor = .bottom
        }
        scrollToEnd(proxy, animated: false)
    }

    /// Scrolls the content's end to the bottom, above the composer: the only
    /// way the transcript scrolls itself. It aims at the end marker, never at
    /// a lazy row whose frame may still be an estimate while the keyboard
    /// moves (see `ChatTranscriptEndMarker`).
    func scrollToEnd(_ proxy: ScrollViewProxy, animated: Bool) {
        if animated {
            tracker.state.scrollingToEnd = true
            withAnimation { proxy.scrollTo(ChatTranscriptEndMarker.id, anchor: .bottom) }
        } else {
            proxy.scrollTo(ChatTranscriptEndMarker.id, anchor: .bottom)
        }
    }

    /// The waiting caption was tapped: bring the pending card into the
    /// middle of the viewport. The geometry callbacks then read the
    /// owner as no longer at the bottom, so the end is not pulled back
    /// over the card.
    func scrollToPendingCard(_ proxy: ScrollViewProxy) {
        let target: ChatTimelineRow.ID?
        switch session.transcript.pendingCard {
        case .help(let id): target = .help(id)
        case .secret(let id): target = .secret(id)
        case .approval(let id): target = .approval(id)
        case nil: target = nil
        }
        guard let target else { return }
        if reduceMotion {
            proxy.scrollTo(target, anchor: .center)
        } else {
            withAnimation { proxy.scrollTo(target, anchor: .center) }
        }
    }

    /// Scrolls to the transcript's last item when the change calls for it:
    /// always for the owner's own send and a new approval, and for the rest
    /// of Max's additions only when the owner reads at the bottom. Only the
    /// dots animate in.
    func followTail(from old: ChatScrollTail, to new: ChatScrollTail, proxy: ScrollViewProxy) {
        guard
            chatScrollFollowsTail(
                from: old, to: new, atBottom: tracker.state.atBottom, ownerScrolling: tracker.motion == .owner
            )
        else { return }
        tracker.state.selfScrolls = 0
        scrollToEnd(proxy, animated: chatScrollAnimatesTail(from: old, to: new))
    }
}

extension ChatScreen {
    /// A further part of a live reply just showed: scroll so its top is
    /// at the top of the visible area, not to the bottom, so the owner
    /// reads it from its start without scrolling back. Only while the
    /// owner follows the arrival (at the end, or already following this
    /// reply's parts) and is not scrolling themselves; a part that
    /// arrives while they read elsewhere moves nothing. Following a part
    /// leaves the end, so the geometry follow stops pulling back to it
    /// and the jump circle offers the way down.
    func scrollToRevealedPart(_ part: ChatReplyPartID, proxy: ScrollViewProxy) {
        let following = tracker.state.atBottom || tracker.partScrollMessageID == part.messageID
        guard following, tracker.motion != .owner else { return }
        tracker.partScrollMessageID = part.messageID
        tracker.state.atBottom = false
        tracker.state.scrollingToEnd = false
        if sizeChangeAnchor != .top {
            sizeChangeAnchor = .top
        }
        if reduceMotion {
            proxy.scrollTo(part, anchor: .top)
        } else {
            withAnimation { proxy.scrollTo(part, anchor: .top) }
        }
    }
}
