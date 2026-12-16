#if os(macOS)
import AppKit
import SwiftUI

/// The MaxAgent login item inside this app bundle: the process the
/// Full Disk Access grant must name, which the owner otherwise has to
/// hunt for inside the bundle by hand (task 870). Pure, so the tests
/// cover the path without a built app.
public func maxAgentAppURL(bundleURL: URL) -> URL {
    bundleURL
        .appendingPathComponent("Contents/Library/LoginItems/MaxAgent.app")
}

/// Shows MaxAgent in Finder, selected, so it can be dragged into the
/// Full Disk Access list. A thin adapter over `NSWorkspace`.
@MainActor
public func showMaxAgentInFinder() {
    NSWorkspace.shared.activateFileViewerSelecting(
        [maxAgentAppURL(bundleURL: Bundle.main.bundleURL)]
    )
}

/// The one-click way to MaxAgent, beside the Full Disk Access row in
/// setup and in Settings → Permissions, so the two always agree.
public struct ShowMaxAgentInFinderButton: View {
    let accessibilityIdentifier: String

    public init(accessibilityIdentifier: String) {
        self.accessibilityIdentifier = accessibilityIdentifier
    }

    public var body: some View {
        Button(
            String(localized: "Show MaxAgent in Finder", table: "Permissions", bundle: .module)
        ) {
            showMaxAgentInFinder()
        }
        .buttonStyle(.bordered)
        .maxPointerCursor()
        .controlSize(.small)
        .accessibilityIdentifier(accessibilityIdentifier)
    }
}
#endif
