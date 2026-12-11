import MaxKit
import SwiftUI

/// The report context for one root state: the connection in the
/// report's terms and the visible screen. A ready root is usable and
/// carries its client; offline, starting and unavailable queue, and a
/// version mismatch holds flushing until the versions match.
@MainActor
func macReportContext(connection: MacConnection, selection: Destination?) -> MacReportContext {
    let screen = selection?.rawValue ?? Destination.chat.rawValue
    let conversationID = selection == .chat ? connection.session?.openConversationID : nil
    let chat = connection.session?.connectionState
    let root: ReportRootConnection
    let client: MaxClient?
    switch connection {
    case .ready(_, _, _, _, let readyClient):
        root = .usable
        client = readyClient
    case .offline:
        root = .offline
        client = nil
    case .needsUpdate:
        root = .needsUpdate
        client = nil
    case .starting, .unavailable:
        root = .unavailable
        client = nil
    }
    return MacReportContext(
        root: root, chat: chat, client: client,
        versionsMatch: client != nil, screen: screen,
        conversationID: conversationID
    )
}

/// The root's problem-report hooks: keeps the center's context current
/// as the connection and the visible screen move, and flushes the
/// outbox on launch and whenever the connection becomes usable again.
struct MacReportHooks: ViewModifier {
    let center: MacReportCenter
    let connection: MacConnection
    let selection: Destination?

    func body(content: Content) -> some View {
        content
            .onAppear { updateContext() }
            .onChange(of: selection) { _, _ in updateContext() }
            .onChange(of: connection.session?.connectionState) { _, _ in updateContext() }
            .onChange(of: connection.session?.openConversationID) { _, _ in updateContext() }
            .task(id: readyIdentity) {
                updateContext()
                if case .ready(_, _, _, _, let client) = connection {
                    await center.flush(client: client)
                }
            }
    }

    /// Changes with every new connection: the chat session's identity
    /// while ready, so a reconnect with a new client flushes again, and
    /// nil otherwise.
    private var readyIdentity: ObjectIdentifier? {
        guard case .ready(let session, _, _, _, _) = connection else { return nil }
        return ObjectIdentifier(session)
    }

    private func updateContext() {
        center.updateContext(macReportContext(connection: connection, selection: selection))
    }
}
