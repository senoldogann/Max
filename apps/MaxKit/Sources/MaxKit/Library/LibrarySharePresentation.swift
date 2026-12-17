import Foundation
import SwiftUI
#if os(iOS)
    import UIKit
#else
    import AppKit
#endif

#if os(macOS)
    struct LibraryShareAnchor: NSViewRepresentable {
        let onMake: (NSView) -> Void

        func makeNSView(context: Context) -> NSView {
            let view = NSView()
            onMake(view)
            return view
        }

        func updateNSView(_ view: NSView, context: Context) {}
    }
#endif

#if os(iOS)
    /// The share sheet; the presenter owns and deletes the temp file.
    struct LibraryShareSheet: UIViewControllerRepresentable {
        let url: URL

        func makeUIViewController(context: Context) -> UIActivityViewController {
            UIActivityViewController(activityItems: [url], applicationActivities: nil)
        }

        func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
    }
#endif

/// Immutable identity of one presented export sheet or save
/// panel (task 961): minted when the sheet is registered,
/// carried by value in the sheet body, and named again at
/// dismissal. Reading mutable view state in `onDisappear`
/// instead can name a newer sheet, so the old callback
/// dismisses the new sheet in the model and circumvents its
/// stale-presentation check (dot's review of #1143/#1145).
/// The sheet identity is minted per presentation, so two
/// sheets of one viewer presentation still differ.
struct LibrarySheetCapture: Equatable, Sendable {
    let sheetID: UUID
    let presentation: UUID?

    init(presentation: UUID?, sheetID: UUID = UUID()) {
        self.sheetID = sheetID
        self.presentation = presentation
    }
}

/// Which export sheet is registered now (task 961). A
/// dismissal is honoured only for the registered capture and
/// consumes it, so an old sheet's dismissal delivered after a
/// new sheet registered is inert and the new sheet stays
/// open; a duplicate dismissal is inert too.
struct LibrarySheetRegistry: Sendable {
    private(set) var current: LibrarySheetCapture?

    mutating func register(_ capture: LibrarySheetCapture) {
        current = capture
    }

    mutating func dismiss(_ capture: LibrarySheetCapture) -> Bool {
        guard current == capture else { return false }
        current = nil
        return true
    }
}
