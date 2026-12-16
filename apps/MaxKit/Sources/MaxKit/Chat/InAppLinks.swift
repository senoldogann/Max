import SwiftUI

/// Where a link tapped in the chat opens (task 642). The one decision for
/// every Markdown link and every card: an `https` page opens inside Max, in
/// Safari's view on the iPhone and in a private web sheet on the Mac;
/// anything else (`mailto:`, `tel:`, `http:`, an app's own scheme) keeps the
/// system's behavior.
public enum LinkRoute: Equatable, Sendable {
    case inApp(URL)
    case system

    public init(_ url: URL) {
        guard url.scheme?.lowercased() == "https", let host = url.host(), !host.isEmpty else {
            self = .system
            return
        }
        self = .inApp(url)
    }
}

/// A page the in-app browser shows, as a sheet item.
public struct InAppPage: Identifiable, Hashable, Sendable {
    public let url: URL
    public var id: String { url.absoluteString }

    public init(url: URL) {
        self.url = url
    }
}

/// The host name the Mac browser's toolbar shows, without a leading `www.`.
func displayHost(of url: URL?) -> String {
    guard let host = url?.host(), !host.isEmpty else { return "" }
    return host.hasPrefix("www.") ? String(host.dropFirst(4)) : host
}

public extension View {
    /// Opens every `https` link inside this view in Max's own browser,
    /// through the environment's `openURL`, so Markdown links and card
    /// buttons share one rule. A sheet presented under this view applies it
    /// again, so its links present from the sheet itself.
    func opensLinksInApp() -> some View {
        modifier(InAppLinkHandling())
    }
}

private struct InAppLinkHandling: ViewModifier {
    @State private var page: InAppPage?

    func body(content: Content) -> some View {
        // The binding, not the modifier, goes into the handler.
        let page = $page
        return content
            .environment(\.openURL, OpenURLAction { url in
                switch LinkRoute(url) {
                case .inApp(let target):
                    page.wrappedValue = InAppPage(url: target)
                    return .handled
                case .system:
                    return .systemAction
                }
            })
        #if os(iOS)
            .sheet(item: page) { shown in
                InAppSafariView(url: shown.url) { page.wrappedValue = nil }
                    .ignoresSafeArea()
                    .accessibilityIdentifier("in-app-browser")
            }
        #elseif os(macOS)
            .sheet(item: page) { shown in
                InAppWebSheet(url: shown.url) { page.wrappedValue = nil }
            }
        #endif
    }
}
