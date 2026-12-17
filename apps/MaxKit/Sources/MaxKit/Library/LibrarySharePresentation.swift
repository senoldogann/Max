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
