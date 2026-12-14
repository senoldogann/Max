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
/// Nothing is posted while the owner has Max's main window in front, where
/// Feed and Activity already say it.
@MainActor
final class RunNotifier {
    /// The banner category: the approval notifier's delegate reads the
    /// click and asks the root view to open the run's home chat,
    /// scrolled to that run (task 567).
    nonisolated static let categoryID = "scheduled-run-finished"
    nonisolated static let conversationIDKey = "conversation_id"
    nonisolated static let runIDKey = "run_id"

    private var seenIDs: Set<String> = []
    private var hasSeeded = false
    private let logger = Logger(subsystem: "dev.senoldogan.max", category: "RunNotifier")

    /// One poll's feed answer: notify about the runs that finished since the
    /// last one. The first answer only seeds the ids.
    func applyPolled(_ items: [FeedItem]) async {
        guard hasSeeded else {
            hasSeeded = true
            seenIDs.formUnion(items.map(\.id))
            return
        }
        let fresh = newFinishedRuns(seenIDs: seenIDs, items: items)
        guard !fresh.isEmpty else { return }
        seenIDs.formUnion(fresh.map(\.id))
        guard !AppWindows.mainIsKey else { return }
        guard await NotificationPermission.granted() else { return }
        for item in fresh {
            await post(item)
        }
    }

    private func post(_ item: FeedItem) async {
        let text = runFinishedNotification(item, locale: .current)
        let content = UNMutableNotificationContent()
        content.title = text.title
        content.body = text.body
        content.sound = .default
        content.categoryIdentifier = Self.categoryID
        content.userInfo = [
            Self.conversationIDKey: item.conversationID,
            Self.runIDKey: item.id,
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
