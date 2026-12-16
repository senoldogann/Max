import MaxKit
import SwiftUI

/// The root's wiring for the needs-you list: loads on a usable connection,
/// keeps the icon badge equal to the count, and opens the list sheet.
extension IOSRootView {

    func startNeedsYou(client: MaxClient) async {
        let model = IOSNeedsYouModel()
        needsYou = model
        await model.load(client: client)
        guard connection.client === client else { return }
        await IOSAppBadge.setCount(model.count)
    }

    func refreshNeedsYou(client: MaxClient) async {
        if needsYou == nil { needsYou = IOSNeedsYouModel() }
        await needsYou?.load(client: client)
        guard connection.client === client else { return }
        await IOSAppBadge.setCount(needsYou?.count ?? 0)
    }

    func clearNeedsYou() {
        needsYou = nil
        isNeedsYouPresented = false
        Task { await IOSAppBadge.setCount(0) }
    }

    func openNeedsYou() {
        closeDrawer()
        isNeedsYouPresented = true
        if let client = connection.client {
            Task { await refreshNeedsYou(client: client) }
        }
    }
}
