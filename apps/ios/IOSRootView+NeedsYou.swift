import MaxKit
import OSLog
import SwiftUI

/// The root's wiring for the needs-you list: loads on a usable connection,
/// keeps the icon badge equal to the count, and opens the list sheet.
/// The same refreshes publish the widget snapshot (task 456), so the
/// Home Screen counts move with the badge and nothing polls for them.
extension IOSRootView {

    func startNeedsYou(client: MaxClient) async {
        let model = IOSNeedsYouModel()
        needsYou = model
        await model.load(client: client)
        guard connection.client === client else { return }
        await IOSAppBadge.setCount(model.count)
        await publishWidgetSnapshot(client: client)
    }

    func refreshNeedsYou(client: MaxClient) async {
        if needsYou == nil { needsYou = IOSNeedsYouModel() }
        await needsYou?.load(client: client)
        guard connection.client === client else { return }
        await IOSAppBadge.setCount(needsYou?.count ?? 0)
        await publishWidgetSnapshot(client: client)
    }

    func clearNeedsYou() {
        needsYou = nil
        isNeedsYouPresented = false
        Task { await IOSAppBadge.setCount(0) }
        // Unpaired: the engine is out of reach, and the widget says
        // so instead of keeping the last counts.
        WidgetSnapshotWriter.shared.publish(
            workingCount: 0, needsYouCount: 0, engineRunning: false
        )
    }

    /// The widget snapshot from what this root already knows: the
    /// needs-you count it just loaded and the runs in flight, read
    /// at the same refresh moments. A failed runs read keeps the
    /// last count and logs; it never zeroes a working Max.
    func publishWidgetSnapshot(client: MaxClient) async {
        do {
            lastKnownWorkingCount = try await client.listActiveRuns().count
        } catch {
            Logger(subsystem: "dev.senoldogan.max", category: "widgets")
                .warning("widget working count read failed: \(error)")
        }
        guard connection.client === client else { return }
        WidgetSnapshotWriter.shared.publish(
            workingCount: lastKnownWorkingCount,
            needsYouCount: needsYou?.count ?? 0,
            engineRunning: true
        )
    }

    func openNeedsYou() {
        closeDrawer()
        isNeedsYouPresented = true
        if let client = connection.client {
            Task { await refreshNeedsYou(client: client) }
        }
    }
}
