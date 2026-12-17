import MaxKitCore
import OSLog
import SwiftUI
import WidgetKit

/// The status widget (task 456 slice 2a): Max's fixed state word
/// and counts from the App Group snapshot, never task text (owner
/// decision, 2026-12-16). Direction B, Frosted Liquid Prism: the
/// system glass container, a 4.5:1 scrim, and the opaque card
/// color while Reduce Transparency is on. One source folder builds
/// both extensions; the Mac has no accessory families.
@main
struct MaxWidgetsBundle: WidgetBundle {
    var body: some Widget {
        MaxStatusWidget()
        AskMaxControl()
    }
}

struct MaxStatusEntry: TimelineEntry {
    let date: Date
    /// Nil before the app first writes, or when the stored payload
    /// is damaged; the surface then reads as out of date.
    let snapshot: WidgetSnapshot?

    var state: WidgetState { snapshot?.state(at: date) ?? .stale }
}

struct MaxStatusProvider: TimelineProvider {
    private static let log = Logger(
        subsystem: "dev.senoldogan.max.widgets", category: "timeline"
    )

    nonisolated func placeholder(in context: Context) -> MaxStatusEntry {
        MaxStatusEntry(
            date: Date(),
            snapshot: WidgetSnapshot(
                workingCount: 0, needsYouCount: 0,
                engineRunning: true, updatedAt: Date()
            )
        )
    }

    nonisolated func getSnapshot(
        in context: Context,
        completion: @escaping (MaxStatusEntry) -> Void
    ) {
        completion(context.isPreview ? placeholder(in: context) : entry())
    }

    /// One entry, reloaded once when the snapshot turns stale and
    /// never polled; the apps write and reload on status changes.
    nonisolated func getTimeline(
        in context: Context,
        completion: @escaping (Timeline<MaxStatusEntry>) -> Void
    ) {
        let entry = entry()
        let policy: TimelineReloadPolicy
        if let refresh = entry.snapshot?.refreshDate(after: entry.date) {
            policy = .after(refresh)
        } else {
            policy = .never
        }
        completion(Timeline(entries: [entry], policy: policy))
    }

    nonisolated private func entry() -> MaxStatusEntry {
        var snapshot: WidgetSnapshot?
        do {
            guard let store = WidgetSnapshotStore.inAppGroup() else {
                Self.log.error("widget App Group is not available")
                return MaxStatusEntry(date: Date(), snapshot: nil)
            }
            snapshot = try store.load()
        } catch {
            // A damaged payload must not read as "no snapshot"
            // silently: log it and show the out-of-date state.
            Self.log.error("widget snapshot load failed: \(error)")
        }
        return MaxStatusEntry(date: Date(), snapshot: snapshot)
    }
}

struct MaxStatusWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(
            kind: WidgetSnapshot.timelineKind,
            provider: MaxStatusProvider()
        ) { entry in
            MaxStatusView(entry: entry)
        }
        .configurationDisplayName("Max status")
        .description("What Max is doing, and what needs you.")
        .supportedFamilies(Self.families)
    }

    private static var families: [WidgetFamily] {
        #if os(iOS)
        [.systemSmall, .systemMedium,
         .accessoryCircular, .accessoryRectangular, .accessoryInline]
        #else
        [.systemSmall, .systemMedium]
        #endif
    }
}

/// Where taps land, spelled here because the extension links only
/// MaxKitCore: needs-you opens Approvals (the Mac inspector), Ask
/// Max opens the composer. The apps read them as `MaxDeepLink`
/// `.show(.approvals)` and `.compose` (task 456 slice 2b).
enum MaxWidgetLink {
    static let approvals = URL(string: "max://show/approvals")
    static let ask = URL(string: "max://compose")
}
