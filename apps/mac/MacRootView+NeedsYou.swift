import MaxKit
import SwiftUI

/// The Mac root's wiring for the needs-you list: it loads once a connection is
/// ready, feeds the rail entry's count, and opens the list sheet on a click.
extension MacRootView {

    /// Loads the list for the current client, keeping the last one while a
    /// reload fails.
    func loadNeedsYouIfNeeded() async {
        guard let client = connection.client else { return }
        if needsYou == nil { needsYou = MacNeedsYouModel() }
        await needsYou?.load(client: client)
    }

    /// Opens the list sheet from the rail entry and reads the engine afresh.
    func openNeedsYou() {
        isNeedsYouPresented = true
        Task { await loadNeedsYouIfNeeded() }
    }
}
