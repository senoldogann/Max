import MaxKit
import SwiftUI

/// The report context for one root state: the connection in the
/// report's terms and the visible screen. A ready root is usable;
/// offline, needs-update, starting and unavailable keep their names.
@MainActor
func macReportContext(
    connection: MacConnection, selection: Destination?, visibleInspector: InspectorPanel?
) -> MacReportContext {
    let screen = visibleInspector?.reportSegment.screen(in: .inspector)
        ?? selection?.rawValue ?? Destination.chat.rawValue
    let conversationID = selection == .chat ? connection.session?.openConversationID : nil
    let chat = connection.session?.connectionState
    let root: ReportRootConnection
    switch connection {
    case .ready:
        root = .usable
    case .offline:
        root = .offline
    case .needsUpdate:
        root = .needsUpdate
    case .starting, .unavailable:
        root = .unavailable
    }
    return MacReportContext(
        root: root, chat: chat, screen: screen, conversationID: conversationID
    )
}

/// The root's problem-report hooks: keeps the center's context current
/// as the connection and the visible screen move, hands the center the
/// usable client (flushing the outbox) on launch and whenever the
/// connection becomes usable again, and takes it back when it is not.
struct MacReportHooks: ViewModifier {
    let center: MacReportCenter
    let connection: MacConnection
    let selection: Destination?
    let visibleInspector: InspectorPanel?

    func body(content: Content) -> some View {
        content
            .onAppear { updateContext() }
            .onChange(of: selection) { _, _ in updateContext() }
            .onChange(of: visibleInspector) { _, _ in updateContext() }
            .onChange(of: connection.session?.connectionState) { _, _ in updateContext() }
            .onChange(of: connection.session?.openConversationID) { _, _ in updateContext() }
            .task(id: readyIdentity) {
                updateContext()
                if case .ready(let session, _, _, _, let client) = connection {
                    center.connectionUsable(client: client, reportMetricsSupported: session.supportsReportMetrics)
                    await center.flushQueued()
                } else {
                    center.connectionLost()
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
        center.updateContext(macReportContext(
            connection: connection, selection: selection, visibleInspector: visibleInspector
        ))
    }
}
