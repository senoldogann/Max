import MaxKit
import SwiftUI

/// Connecting to maxd from the Mac root: a launch or manual connect, and
/// the retry that keeps an offline chat when it can (task 474).
extension MacRootView {
    /// Opens maxd and starts the chat; the chat's first round is the one
    /// version check, and only an agreeing engine gets the other sessions.
    /// A second call while one is in flight is a no-op. The replaced
    /// chat's `ChatSession.handover()` is read before the connect to
    /// prepare the new chat's start, and again after it to finish, so
    /// text typed while maxd was coming back is kept too.
    func connect(recoveringChat: ChatSession? = nil) async {
        // The screen tour pins a connection screen in test mode (task
        // 665); a retry lands back on the same screen, as a failed retry
        // against a down maxd does.
        if let fixture = MacConnection.tourFixture {
            connection = fixture
            return
        }
        guard !isConnecting else { return }
        isConnecting = true
        defer {
            isConnecting = false
            // An engine change can cancel this task before its replacement can connect.
            if reconnectWhenIdle {
                reconnectWhenIdle = false
                Task { await connect() }
            }
        }
        let previous = connection.session
        let recovery = recoveringChat === previous ? recoveringChat : nil
        let erasedAt = eraseGeneration
        var next = await MacConnection.connect(handover: previous?.handover(), recoveringChat: recovery)
        guard !Task.isCancelled else {
            // A replacement may already be polling; the retained chat must keep watching.
            if let replacement = next.session, replacement !== connection.session {
                replacement.stopWatching()
            }
            return
        }
        guard eraseGeneration == erasedAt else {
            // An erase ran meanwhile; this chat may have loaded and cached the erased one
            // (recheck-386-r2), so its cached transcript is deleted too (recheck-386-r3).
            // The previous chat was already forgotten by `afterOwnerErase()`.
            if let replacement = next.session, replacement !== previous {
                await replacement.forgetAfterOwnerErase()
            }
            return
        }
        // The live models held through the offline spell, and the open
        // browser sheet's stream, carry into the reconnected chat.
        next = adoptingHeldLive(next)
        keepChatLiveBrowser(into: next)
        switch next {
        case .ready(_, _, _, _, let client):
            activitySession = ActivitySession(client: client, limit: 50)
            feedSession = FeedSession(client: client, limit: 50)
            ideasSession = IdeasSession(client: client)
            schedulesSession = SchedulesSession(client: client)
            approvalsSession = ApprovalsSession(client: client)
            sideChatList = SideChatList(client: client)
        case .offline(let kept) where kept === previous:
            guard connection.session === kept else { return }
            finishConnect(next)
            if kept.isConnected {
                // A watch return arrived during the manual attempt.
                Task { await connect(recoveringChat: kept) }
            }
            return
        case .offline:
            // maxd is only away: the list sessions are kept, so an open
            // editor sheet keeps the draft the owner typed while it
            // restarts (task 304). The next ready connect rebuilds them.
            break
        case .starting, .needsUpdate, .unavailable:
            dropSessions()
        }
        finishConnect(next)
        await reloadSideChats()
    }

    func finishConnect(_ next: MacConnection) {
        let current = connection.session
        let replacement = next.session
        if replacement === current {
            connection = next
            return
        }
        let handover = current?.handover()
        current?.stopWatching()
        connection = next
        if let handover {
            replacement?.finish(replacing: handover)
        }
    }

    /// Runs the launch check again without overlapping a retry.
    func retry() {
        guard !isRetrying else { return }
        isRetrying = true
        Task {
            if case .offline(let session) = connection {
                await connect(recoveringChat: session)
            } else {
                await connect()
            }
            isRetrying = false
        }
    }
}
