#if os(iOS)
    import SafariServices
    import SwiftUI

    /// The iPhone's in-app browser: Safari's own view controller, so the
    /// page gets Safari's reader, sharing and "Open in Safari" while the
    /// owner stays in Max. It shares no cookies with the app.
    struct InAppSafariView: UIViewControllerRepresentable {
        let url: URL
        let onDone: () -> Void

        func makeCoordinator() -> Coordinator {
            Coordinator(onDone: onDone)
        }

        func makeUIViewController(context: Context) -> SFSafariViewController {
            let configuration = SFSafariViewController.Configuration()
            configuration.entersReaderIfAvailable = false
            configuration.barCollapsingEnabled = true
            let controller = SFSafariViewController(url: url, configuration: configuration)
            controller.dismissButtonStyle = .close
            controller.delegate = context.coordinator
            return controller
        }

        func updateUIViewController(_ controller: SFSafariViewController, context: Context) {
            context.coordinator.onDone = onDone
        }

        /// Safari's Close button ends the sheet.
        @MainActor
        final class Coordinator: NSObject, SFSafariViewControllerDelegate {
            var onDone: () -> Void

            init(onDone: @escaping () -> Void) {
                self.onDone = onDone
            }

            nonisolated func safariViewControllerDidFinish(_ controller: SFSafariViewController) {
                MainActor.assumeIsolated { onDone() }
            }
        }
    }
#endif
