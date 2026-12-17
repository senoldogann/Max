import SwiftUI
import MaxKit

/// The profile sheet: the close circle, the avatar, the name and the
/// connection status, and the six-segment bar. Every segment runs on the
/// connection's client, or shows why there is no connection; Approvals also
/// reads the open chat from `chatSession` for its ask-first switch. The header
/// stays fixed so those screens scroll themselves instead of nesting inside
/// the sheet's scroll view.
struct ProfileSheet: View {

    let connection: IOSConnection
    let chatSession: ChatSession?
    /// Opens one conversation from an activity row: the sheet closes first, so
    /// the chat comes up on the screen the feed uses too.
    /// Conversation id, and the library target when a library
    /// item named it (tasks 914, 951); nil for any other open.
    let onOpenConversation: (String, LibraryChatTarget?) -> Void
    /// The way back the root built for this connection, so the segments
    /// offer the same button as the main screen instead of deciding
    /// again; nil while unpaired or connected.
    let unavailableButton: IOSUnavailableButton?
    let onVisibleSegment: (ProfileSegmentedBar.Segment) -> Void
    /// The file a tapped soul_changed push asked to see, opened in the shared
    /// viewer once Soul and Memory has it.
    let initialSoulFile: MemoryDocumentFile?

    @Environment(\.dismiss) private var dismiss
    /// The segment on show, owned by the root (task 433, slice 3):
    /// a manual change writes back through this binding, so the
    /// root always knows the segment actually shown and a push
    /// naming the opening segment still switches to it. A push
    /// writes the same value from the other side.
    @Binding private var segment: ProfileSegmentedBar.Segment
    @State private var identitySession: MemoryDocumentSession?
    @State private var activitySession: ActivitySession?
    @State private var schedulesSession: SchedulesSession?
    @State private var approvalsSession: ApprovalsSession?
    @State private var librarySession: LibrarySession?
    /// The Soul and Memory sessions, kept here rather than in their
    /// segment so a draft survives a segment switch and an offline
    /// spell; the reconnect adopts its client into them (task 728).
    @State private var memoryDocuments: MemoryDocumentsSession?
    /// The top bar's plus asked the Schedules segment for its empty editor.
    @State private var creatingSchedule = false
    /// The client the Live view segment last ran on, kept through an
    /// offline switch so a short engine restart never closes the browser
    /// sheet or the desktop stream the owner has open.
    @State private var liveClient: MaxClient?
    /// What the Live view segment has open, reported by the segment.
    @State private var liveOpen: LiveOpenSurfaces = []

    init(
        connection: IOSConnection,
        chatSession: ChatSession?,
        segment: Binding<ProfileSegmentedBar.Segment>,
        initialSoulFile: MemoryDocumentFile? = nil,
        onOpenConversation: @escaping (String, LibraryChatTarget?) -> Void,
        unavailableButton: IOSUnavailableButton?,
        onVisibleSegment: @escaping (ProfileSegmentedBar.Segment) -> Void
    ) {
        self.connection = connection
        self.chatSession = chatSession
        _segment = segment
        self.initialSoulFile = initialSoulFile
        self.onOpenConversation = onOpenConversation
        self.unavailableButton = unavailableButton
        self.onVisibleSegment = onVisibleSegment
        let sessions = Self.sessions(for: connection)
        _identitySession = State(initialValue: sessions.identity)
        _activitySession = State(initialValue: sessions.activity)
        _schedulesSession = State(initialValue: sessions.schedules)
        _approvalsSession = State(initialValue: sessions.approvals)
        _librarySession = State(initialValue: sessions.library)
        if case .connected(let client, _) = connection {
            _memoryDocuments = State(initialValue: MemoryDocumentsSession(client: client))
            _liveClient = State(initialValue: client)
        }
    }

    /// The sessions for one connection: fresh clients while connected,
    /// none without one.
    private static func sessions(for connection: IOSConnection) -> (
        identity: MemoryDocumentSession?, activity: ActivitySession?,
        schedules: SchedulesSession?, approvals: ApprovalsSession?,
        library: LibrarySession?
    ) {
        guard case .connected(let client, _) = connection else {
            return (nil, nil, nil, nil, nil)
        }
        return (
            MemoryDocumentSession(file: .identity, client: client),
            ActivitySession(client: client, limit: 50),
            SchedulesSession(client: client),
            ApprovalsSession(client: client),
            LibrarySession(client: client, limit: 50)
        )
    }

    /// Rebuilds the sessions when the connection changes, so a reconnect
    /// tapped in the sheet loads the segments on the live client, and a
    /// connection that only the owner can bring back drops them to the
    /// unavailable view with its way back.
    ///
    /// A connection that is only away keeps them. The open editor sheet is
    /// presented by `SchedulesScreen`, so dropping its session would close
    /// the sheet and lose the draft the owner typed while Max on the Mac
    /// restarted (task 304). The same segment, rebuilt on the new client
    /// when it returns, carries that draft across the restart.
    private func rebuildSessions() {
        if connection.key.keepsSessions { return }
        let sessions = Self.sessions(for: connection)
        identitySession = sessions.identity
        activitySession = sessions.activity
        schedulesSession = sessions.schedules
        approvalsSession = sessions.approvals
        librarySession = sessions.library
        if case .connected(let client, _) = connection {
            liveClient = client
            // The same sessions on the new client, so a draft typed
            // before the offline spell saves against its base hash.
            if let memoryDocuments {
                memoryDocuments.adopt(client: client)
            } else {
                memoryDocuments = MemoryDocumentsSession(client: client)
            }
        } else {
            memoryDocuments = nil
        }
        liveOpen = LiveOfflineHold.surfaces(open: liveOpen, phase: connection.livePhase)
        if liveOpen.isEmpty, !connection.isConnected {
            liveClient = nil
        }
    }

    /// The current client while connected, nil while offline.
    private var connectedClient: MaxClient? {
        if case .connected(let client, _) = connection {
            return client
        }
        return nil
    }

    /// The client the Live view segment runs on: the current one while
    /// connected; while offline, the last one, but only when the segment
    /// has a stream open (`LiveOfflineHold`), so its sheet and streams
    /// stay and keep retrying until maxd is back. Nil shows why there is
    /// no connection instead.
    private var liveSegmentClient: MaxClient? {
        guard LiveOfflineHold.keepsLiveView(open: liveOpen, phase: connection.livePhase) else {
            return nil
        }
        if case .connected(let client, _) = connection {
            return client
        }
        return liveClient
    }

    /// Every segment starts 16 pt under the bar and pads only its sides and
    /// bottom, so switching segments never moves the content's top edge.
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 16) {
                topBar
                identity
                ProfileSegmentedBar(selection: Binding(get: { segment }, set: { select($0) }))
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.top, MaxTheme.Spacing.screenMargin)
            segmentContent
        }
        .background(MaxTheme.ColorToken.background.color)
        .onAppear { onVisibleSegment(segment) }
        .onChange(of: connection.key) { _, _ in rebuildSessions() }
        .task(id: identitySession.map(ObjectIdentifier.init)) { await identitySession?.load() }
        .onChange(of: segment) { _, segment in
            // Leaving the segment stops its streams, so nothing is held open.
            if segment != .liveView { liveOpen = [] }
            onVisibleSegment(segment)
        }
    }

    private func select(_ segment: ProfileSegmentedBar.Segment) {
        // Writing the binding is the report: the root tracks the
        // manual change, and `onChange(of: segment)` above tells
        // the report logic which segment is visible now.
        self.segment = segment
    }

    /// The avatar sits in the same row as the close circle, level with it,
    /// as in the reference. The trailing 44 pt slot balances the close
    /// circle so the avatar stays centered; on Schedules it holds the plus
    /// that adds one, mirroring the close circle (owner, 2026-12-15).
    private var topBar: some View {
        HStack {
            CircleIconButton(icon: .close, label: String(localized: "Close the profile"), diameter: 44) {
                dismiss()
            }
            .accessibilityIdentifier("profile-close")
            Spacer()
            avatar
            Spacer()
            trailingControl
        }
    }

    @ViewBuilder
    private var trailingControl: some View {
        if segment == .schedules, schedulesSession != nil {
            CircleIconButton(icon: .plus, label: SchedulesScreen.createLabel, diameter: 44) {
                creatingSchedule = true
            }
            .accessibilityIdentifier("schedules-create")
        } else {
            Color.clear.frame(width: 44, height: 44)
        }
    }

    /// The header name is IDENTITY.md's Name line, the one source;
    /// the seeded name shows while it loads or without a connection.
    private var assistantName: String {
        identitySession?.document.flatMap { identityName(content: $0.content) } ?? "Max"
    }

    private var identity: some View {
        VStack(spacing: 6) {
            MaxTheme.verbatim(assistantName, style: .profileHeaderName)
            connectionStatus
        }
        .frame(maxWidth: .infinity)
    }

    private var avatar: some View {
        ProfileSheetAvatar(chatSession: chatSession)
    }

    /// A short status only when something is wrong (task 854): a muted
    /// plug and "Not connected" / "Not paired". Connected says
    /// nothing. Why there is no connection is said once, by the
    /// segment below, never twice.
    @ViewBuilder
    private var connectionStatus: some View {
        switch connection {
        case .connected:
            EmptyView()
        case .unpaired:
            statusLine(
                icon: .plug, ink: .textSecondary, badge: .surfaceMuted,
                label: "Not paired", labelColor: .textSecondary
            )
        case .offline, .unavailable:
            statusLine(
                icon: .plug, ink: .textSecondary, badge: .surfaceMuted,
                label: "Not connected", labelColor: .textSecondary
            )
        }
    }

    /// One status: a 10 pt glyph in an 18 pt badge, then the word.
    private func statusLine(
        icon: MaxIcon, ink: MaxTheme.ColorToken, badge: MaxTheme.ColorToken,
        label: LocalizedStringResource, labelColor: MaxTheme.ColorToken
    ) -> some View {
        HStack(spacing: 6) {
            icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 10, height: 10)
                .foregroundStyle(ink.color)
                .frame(width: 18, height: 18)
                .background(badge.color, in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(label, style: .body, color: labelColor)
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var segmentContent: some View {
        switch segment {
        case .activity:
            if let activitySession {
                // The screen loads on every appearance, and again for a
                // session a reconnect built, so switching back to the
                // segment shows current rows. A row waiting on an approval
                // opens the Approvals segment, the same sheet keyed by
                // segment the root view presents.
                ActivityScreen(
                    embeddedSession: activitySession,
                    onOpenApproval: { _ in select(.approvals) },
                    onOpenConversation: { id in
                        dismiss()
                        onOpenConversation(id, nil)
                    }
                )
            } else {
                unavailable
            }
        case .schedules:
            if let schedulesSession {
                SchedulesScreen(
                    embeddedSession: schedulesSession,
                    createRequest: $creatingSchedule,
                    onOpenConversation: { id in
                        dismiss()
                        onOpenConversation(id, nil)
                    }
                )
            } else {
                unavailable
            }
        case .approvals:
            if let approvalsSession {
                ApprovalsSegment(session: approvalsSession, chatSession: chatSession)
            } else {
                unavailable
            }
        case .liveView:
            // One branch for connected and offline, so the segment, its
            // browser sheet and its desktop stream survive the switch.
            if let client = liveSegmentClient {
                LiveViewSegment(client: client, phase: connection.livePhase, open: $liveOpen)
            } else {
                unavailable
            }
        case .library:
            if let librarySession {
                LibraryScreen(session: librarySession) { target in
                    dismiss()
                    onOpenConversation(target.conversationID, target)
                }
            } else {
                unavailable
            }
        case .soulAndMemory:
            // One branch while the sessions exist, connected or only
            // away, so an open editor and its draft survive the
            // offline switch, as the schedules editor does (task 728).
            // The header's IDENTITY.md session goes down to the segment, so
            // a rename there updates the name above the bar (review-423).
            if let memoryDocuments, let identitySession {
                SoulAndMemorySegment(
                    documents: memoryDocuments, identity: identitySession,
                    opensSOULFile: initialSoulFile == .soul,
                    client: connectedClient
                )
            } else {
                unavailable
            }
        }
    }

    /// Why a segment has nothing to show, said once under the bar: the
    /// connection's reason, or how to pair while unpaired.
    private var unavailable: some View {
        IOSUnavailableView(
            title: connection.unavailableTitle,
            reason: unavailableReason,
            button: unavailableButton
        )
    }

    private var unavailableReason: String {
        switch connection {
        case .unpaired:
            return String(localized: "Pair this iPhone with Max on your Mac.")
        case .connected:
            return ""
        case .offline(_, let reason), .unavailable(let reason, _):
            return reason
        }
    }
}

/// The profile's avatar, following the open chat's run. The transcript is
/// read here, so a run moving on redraws the avatar, not the sheet.
private struct ProfileSheetAvatar: View {
    let chatSession: ChatSession?

    var body: some View {
        AvatarView(
            state: chatSession?.avatarState ?? .sleeping, size: MaxTheme.Spacing.avatarSize
        ) { state in
            chatSession?.reactionFinished(state)
        }
    }
}
