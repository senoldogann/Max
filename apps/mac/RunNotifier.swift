import AppKit
import Foundation
import MaxKit
import Observation
import os
import UserNotifications

/// Tells the owner when scheduled work ends.
///
/// Driven by `MaxStatusPoller`'s poll, so a run that finishes while no chat is
/// open still reaches the owner. Each run notifies at most once: the ids in
/// the first feed answer are taken as already read, because those rows
/// finished before this app could have noticed them and Feed still lists
/// them, and every poll after that reports only the runs that just arrived.
/// While Max is the active app a finished run posts nothing (task 884,
/// the same decision the iPhone makes for a push), and never while
/// the main window is key: about the chat already on screen it
/// refreshes that chat instead (task 229), and about any other chat
/// the activity and the conversation list the owner is looking at
/// already show it. Only with Max inactive does a finished run
/// banner.
@MainActor
final class RunNotifier {
    /// The banner category: the approval notifier's delegate reads the
    /// click and asks the root view to open the run's home chat,
    /// scrolled to that run (task 567).
    nonisolated static let categoryID = "scheduled-run-finished"
    nonisolated static let conversationIDKey = "conversation_id"
    nonisolated static let runIDKey = "run_id"

    /// The conversation on screen right now, kept current by the root
    /// view; read only while the main window is key.
    var visibleConversationID: String?
    /// Refreshes the open chat, set by the root view with the session
    /// it runs.
    var onRefreshOpenChat: (() -> Void)?

    private var seenIDs: Set<String> = []
    private var hasSeeded = false
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "RunNotifier")

    /// One poll's feed answer: notify about the runs that finished since the
    /// last one. The first answer only seeds the ids.
    func applyPolled(_ items: [FeedItem], origin: String, isCurrent: () -> Bool) async {
        guard hasSeeded else {
            hasSeeded = true
            seenIDs.formUnion(items.map(\.id))
            return
        }
        let fresh = newFinishedRuns(seenIDs: seenIDs, items: items)
        guard !fresh.isEmpty else { return }
        seenIDs.formUnion(fresh.map(\.id))
        let visible = AppWindows.mainIsKey ? visibleConversationID : nil
        var toPost: [FeedItem] = []
        for item in fresh {
            switch pushPresentation(
                kind: .runFinished(conversationID: item.conversationID, runID: item.id),
                appInForeground: NSApp.isActive || AppWindows.mainIsKey,
                openConversationID: visible
            ) {
            case .refreshOpenChat:
                onRefreshOpenChat?()
            case .quiet:
                break
            case .banner:
                toPost.append(item)
            }
        }
        guard !toPost.isEmpty else { return }
        guard await NotificationPermission.granted() else { return }
        for item in toPost where isCurrent() {
            await post(item, origin: origin)
        }
    }

    private func post(_ item: FeedItem, origin: String) async {
        let text = runFinishedNotification(item, locale: .current)
        let content = UNMutableNotificationContent()
        content.title = text.title
        content.body = text.body
        content.sound = .default
        content.categoryIdentifier = Self.categoryID
        content.userInfo = [
            // The kind the presentation rule reads (task 884), in the
            // same shape a push carries.
            "kind": "run_finished",
            Self.conversationIDKey: item.conversationID,
            Self.runIDKey: item.id,
            ApprovalNotifier.localOriginKey: origin,
        ]
        let request = UNNotificationRequest(
            identifier: "run-\(item.id)", content: content, trigger: nil
        )
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            // The id stays seen, so a failed post never retries as a second
            // notification for the same run.
            logger.warning(
                "run notification failed: \(error.localizedDescription, privacy: .public)"
            )
        }
    }
}
