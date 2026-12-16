#if os(macOS)
    import AppKit
    import SwiftUI
    import WebKit

    /// The Mac's in-app browser (task 642, `docs/mac-design.md`, "In-app
    /// browser"): a sheet over the chat with back, forward, reload, the
    /// page's host and "Open in browser". The web view keeps nothing: a
    /// non-persistent data store per sheet, no script message handlers, so a
    /// page can neither read Max's state nor leave cookies behind.
    struct InAppWebSheet: View {
        let url: URL
        let onClose: () -> Void

        /// Made once the sheet appears, not in `init`, so a parent update
        /// that rebuilds this view never starts a second web view.
        @State private var model: InAppWebModel?

        var body: some View {
            VStack(spacing: 0) {
                if let model {
                    toolbar(model)
                    Divider()
                    InAppWebViewHost(webView: model.webView)
                } else {
                    Spacer()
                }
            }
            .onAppear {
                if model == nil { model = InAppWebModel(url: url) }
            }
            .frame(minWidth: 720, idealWidth: 960, minHeight: 520, idealHeight: 720)
            .background(MaxTheme.ColorToken.background.color)
            .onExitCommand(perform: onClose)
            .accessibilityIdentifier("in-app-browser")
        }

        private func toolbar(_ model: InAppWebModel) -> some View {
            HStack(spacing: 4) {
                control(.arrowLeft, label: localized("Back", table: "Chat"), id: "in-app-browser-back", enabled: model.canGoBack) {
                    model.webView.goBack()
                }
                .keyboardShortcut("[", modifiers: .command)
                control(.arrowRight, label: localized("Forward", table: "Chat"), id: "in-app-browser-forward", enabled: model.canGoForward) {
                    model.webView.goForward()
                }
                .keyboardShortcut("]", modifiers: .command)
                control(.refresh, label: localized("Reload", table: "Memory"), id: "in-app-browser-reload", enabled: true) {
                    model.webView.reload()
                }
                .keyboardShortcut("r", modifiers: .command)
                Text(verbatim: displayHost(of: model.currentURL ?? url))
                    .font(MaxTheme.TextStyle.rowTitle.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .frame(maxWidth: .infinity)
                    .accessibilityIdentifier("in-app-browser-host")
                Button(String(localized: "Open in browser", table: "Chat", bundle: .module)) {
                    NSWorkspace.shared.open(model.currentURL ?? url)
                }
                .buttonStyle(MaxSecondaryCapsuleStyle())
                .accessibilityIdentifier("in-app-browser-open-external")
                control(.close, label: localized("Close", table: "Shared"), id: "in-app-browser-close", enabled: true, action: onClose)
                    .keyboardShortcut("w", modifiers: .command)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
        }

        private func control(
            _ icon: MaxIcon, label: LocalizedStringResource, id: String, enabled: Bool,
            action: @escaping () -> Void
        ) -> some View {
            Button(action: action) {
                icon.view(size: 18)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 32, height: 32)
                    .contentShape(Rectangle())
            }
            .buttonStyle(MaxPressedOpacityStyle())
            .disabled(!enabled)
            .opacity(enabled ? 1 : 0.4)
            .accessibilityLabel(Text(label))
            .help(Text(label))
            .accessibilityIdentifier(id)
        }
    }

    /// The web view and the toolbar's state. WebKit calls the delegates on
    /// the main actor; the state updates after each navigation commits.
    @MainActor
    @Observable
    final class InAppWebModel: NSObject, WKNavigationDelegate, WKUIDelegate {
        let webView: WKWebView
        private(set) var canGoBack = false
        private(set) var canGoForward = false
        private(set) var currentURL: URL?

        init(url: URL) {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = .nonPersistent()
            webView = WKWebView(frame: .zero, configuration: configuration)
            super.init()
            webView.navigationDelegate = self
            webView.uiDelegate = self
            webView.allowsBackForwardNavigationGestures = true
            webView.load(URLRequest(url: url))
        }

        private func refresh() {
            canGoBack = webView.canGoBack
            canGoForward = webView.canGoForward
            currentURL = webView.url
        }

        func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
            refresh()
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            refresh()
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: any Error) {
            refresh()
        }

        /// A link that asks for a new window (`target="_blank"`) opens in
        /// this sheet; the browser never spawns windows of its own.
        func webView(
            _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
            for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if navigationAction.targetFrame == nil, let url = navigationAction.request.url,
               case .inApp = LinkRoute(url) {
                webView.load(navigationAction.request)
            }
            return nil
        }
    }

    private struct InAppWebViewHost: NSViewRepresentable {
        let webView: WKWebView

        func makeNSView(context: Context) -> WKWebView { webView }

        func updateNSView(_ view: WKWebView, context: Context) {}
    }
#endif
