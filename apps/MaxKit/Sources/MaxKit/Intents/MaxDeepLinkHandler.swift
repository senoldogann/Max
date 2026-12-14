import SwiftUI

/// Takes `max://` links and App Intent deliveries for one root view.
///
/// A URL the system hands the app goes to `onLink` at once. A link an intent
/// delivered waits in `MaxDeepLinkInbox` until a root view takes it, so one
/// that arrives before the window exists is not lost.
public struct MaxDeepLinkHandler: ViewModifier {
    /// The number of deliveries this view already handled. A view that comes
    /// back reads it as its own state, so a link is never handled twice.
    @State private var handledCount = 0

    private let onLink: (MaxDeepLink) -> Void

    public init(onLink: @escaping (MaxDeepLink) -> Void) {
        self.onLink = onLink
    }

    public func body(content: Content) -> some View {
        let inbox = MaxDeepLinkInbox.shared
        // Reading the count here is what makes SwiftUI re-run this body when
        // an intent delivers: `onChange` then sees the new number.
        let delivered = inbox.deliveredCount
        return content
            .onOpenURL { url in
                guard let link = MaxDeepLink(url: url) else { return }
                onLink(link)
            }
            .onAppear { takeWaiting(inbox) }
            .onChange(of: delivered) { _, _ in takeWaiting(inbox) }
    }

    @MainActor
    private func takeWaiting(_ inbox: MaxDeepLinkInbox) {
        guard inbox.deliveredCount != handledCount else { return }
        handledCount = inbox.deliveredCount
        for link in inbox.take() {
            onLink(link)
        }
    }
}

extension View {
    /// Handles `max://` links and App Intent deliveries with `onLink`.
    public func maxDeepLinkHandler(_ onLink: @escaping (MaxDeepLink) -> Void) -> some View {
        modifier(MaxDeepLinkHandler(onLink: onLink))
    }
}
