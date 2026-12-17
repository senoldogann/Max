import Foundation
import OSLog
import WidgetKit

/// The one writer both apps publish their widget snapshot through
/// (task 456): save into the App Group, then reload the timeline.
///
/// Callers publish on the status changes they already observe — the
/// Mac status poller's polls, the phone's connection and needs-you
/// refreshes — and `WidgetSnapshot.replaces(_:)` dedupes, so a
/// five-second poll writes and reloads only when a count or the
/// engine state changed, plus one refresh half-way to stale so a
/// live app never reads as out of date. Nothing here polls.
///
/// A missing App Group (the owner's capability step in
/// `docs/widgets.md` is still open) logs once per process instead of
/// on every publish; a failed save logs every time and keeps the
/// last written snapshot, so the next publish retries. Neither is
/// swallowed: the widget reading out of date must have a reason in
/// the log.
/// Thread-safe rather than main-actor isolated: the phone publishes
/// from its root's nonisolated refresh tasks, the Mac from its
/// main-actor poller, and the lock makes both safe. The save inside
/// the lock is one small defaults write.
public final class WidgetSnapshotWriter: @unchecked Sendable {
    public static let shared = WidgetSnapshotWriter()

    private static let log = Logger(
        subsystem: "dev.senoldogan.max", category: "widgets"
    )

    private let lock = NSLock()
    private var lastWritten: WidgetSnapshot?
    private var loggedMissingGroup = false

    init() {}

    public func publish(
        workingCount: Int,
        needsYouCount: Int,
        engineRunning: Bool,
        now: Date = Date()
    ) {
        lock.lock()
        defer { lock.unlock() }
        let snapshot = WidgetSnapshot(
            workingCount: workingCount,
            needsYouCount: needsYouCount,
            engineRunning: engineRunning,
            updatedAt: now
        )
        guard snapshot.replaces(lastWritten) else { return }
        guard let store = WidgetSnapshotStore.inAppGroup() else {
            if !loggedMissingGroup {
                loggedMissingGroup = true
                Self.log.error(
                    "widget App Group is not available; snapshot not written"
                )
            }
            return
        }
        do {
            try store.save(snapshot)
        } catch {
            Self.log.error("widget snapshot save failed: \(error)")
            return
        }
        lastWritten = snapshot
        WidgetCenter.shared.reloadTimelines(ofKind: WidgetSnapshot.timelineKind)
    }
}
