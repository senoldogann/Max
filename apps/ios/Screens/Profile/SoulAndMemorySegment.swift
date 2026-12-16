import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: the assistant's name
/// from IDENTITY.md with its rename pencil, an Edit capsule that opens
/// IDENTITY.md in the shared viewer, and the two compact cards. Each
/// card is the shared MaxKit `MemoryCardView`, the same one the Mac
/// inspector shows. Tapping a card opens the shared MaxKit viewer. All
/// run on the segment's sessions, so a save updates what is behind them,
/// and the name and the file stay one source. IDENTITY.md's session is the
/// profile sheet's, so a rename here renames the header too (review-423).
struct SoulAndMemorySegment: View {

    @Environment(\.scenePhase) private var scenePhase
    /// Owned by the profile sheet, not this segment: switching
    /// segments or going offline removes this view, and the draft
    /// being edited must survive both (task 728).
    let documents: MemoryDocumentsSession
    /// The sheet's session, read here and in the header alike.
    let identity: MemoryDocumentSession
    private var soul: MemoryDocumentSession { documents.soul }
    private var memory: MemoryDocumentSession { documents.memory }
    @State private var viewing: MemoryDocumentSession?
    /// When the card was tapped, for the open-time log (task 853).
    @State private var tappedAt: Date?
    @State private var renaming = false
    @State private var renameDraft = ""
    /// A tapped soul_changed push asked for SOUL.md itself, so the shared
    /// viewer opens once the reload lands (task 276).
    private let opensSOULFile: Bool
    /// The connected client, nil while offline: the recent changes list is
    /// read-only and server-backed, so it shows only with a connection.
    private let client: MaxClient?
    /// One tap opens one viewer: a reload later, or a scene change, does not
    /// open it again over what the owner is reading.
    @State private var openedAnnouncedSOUL = false

    init(
        documents: MemoryDocumentsSession, identity: MemoryDocumentSession,
        opensSOULFile: Bool = false, client: MaxClient?
    ) {
        self.documents = documents
        self.identity = identity
        self.opensSOULFile = opensSOULFile
        self.client = client
    }

    /// The name IDENTITY.md carries, or the seeded name while it loads
    /// or when its Name line is blank: the file is the one source.
    private var assistantName: String {
        identity.document.flatMap { identityName(content: $0.content) } ?? "Max"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                // 22 semibold in the reference, which is profileName;
                // the rowTitle token is 17 semibold.
                HStack(spacing: 8) {
                    MaxTheme.verbatim(assistantName, style: .profileName)
                    renameButton
                    Spacer(minLength: 0)
                }
                IdentityNameNotice(session: identity)
                editButton
                VStack(spacing: 12) {
                    card(session: soul)
                    card(session: memory)
                }
                .opacity(loadFailed ? 0.5 : 1)
                if loadFailed {
                    MaxStateView(
                        icon: .alert, title: localized("Couldn’t load Soul and Memory", table: "Shared"),
                        failure: failureText, action: retry
                    )
                }
                if let client {
                    // Keyed by the client so a reconnect loads on the new one.
                    RecentMemoryChangesView(client: client)
                        .id(ObjectIdentifier(client))
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task {
            await loadAll()
            openAnnouncedSOUL()
        }
        .alert(String(localized: "Rename"), isPresented: $renaming) {
            TextField(String(localized: "Name"), text: $renameDraft)
            Button(String(localized: "Cancel"), role: .cancel) {}
            Button(String(localized: "Save")) { saveRename() }
        }
        .onChange(of: scenePhase) { _, phase in
            // A run may have changed SOUL.md while Max was away, which
            // is what the soul_changed push announced, or IDENTITY.md
            // through an approved change: reload each when the app
            // becomes active, unless a draft is being edited, whose text
            // a load would replace (review-423).
            guard phase == .active else { return }
            for session in [identity, soul] where !session.editing {
                Task { await session.load() }
            }
        }
        .sheet(item: $viewing) { session in
            MemoryDocumentEditor(session: session) { viewing = nil }
                .background(MaxTheme.ColorToken.background.color)
                .accessibilityIdentifier("memory-viewer-\(session.file.rawValue)")
                .onAppear { logMemoryViewerOpen(file: session.file, tappedAt: tappedAt) }
        }
    }

    /// Opens SOUL.md in the shared viewer for a tap, once: the change the push
    /// announced is the file the run left, and the viewer is the one place it
    /// shows (the rules ask for no second diff view). A load that failed opens
    /// nothing, so the failure under the cards stays readable.
    private func openAnnouncedSOUL() {
        guard opensSOULFile, !openedAnnouncedSOUL, soul.document != nil else { return }
        openedAnnouncedSOUL = true
        guard !soul.editing else { return }
        viewing = soul
    }

    private func loadAll() async {
        async let identityLoad: Void = identity.load()
        async let soulLoad: Void = soul.load()
        async let memoryLoad: Void = memory.load()
        _ = await (identityLoad, soulLoad, memoryLoad)
    }

    /// The pencil beside the name: rename writes the Name line of
    /// IDENTITY.md through the same session the viewer edits.
    private var renameButton: some View {
        Button {
            renameDraft = assistantName
            renaming = true
        } label: {
            MaxIcon.pencil.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 18, height: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .frame(
                    width: MaxTheme.Spacing.minTouchTarget,
                    height: MaxTheme.Spacing.minTouchTarget
                )
                .contentShape(Circle())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        // Off while a conflict is unresolved, as on the Mac: a save would
        // be refused until the file is reloaded (review-423).
        .disabled(!identity.renameEnabled)
        .accessibilityLabel("Rename")
        .accessibilityIdentifier("profile-identity-rename")
    }

    /// A rename that does not land says why under the name; a conflict is
    /// retried once on the reloaded file (`MemoryDocumentSession.rename`).
    private func saveRename() {
        let name = renameDraft
        Task { await identity.rename(to: name) }
    }

    /// The first real load failure's reason, in the owner's words; an engine too old to serve
    /// IDENTITY.md is not one, so its notice never hides another file's error (review-423).
    private var failure: String? {
        memoryLoadFailure([identity, soul, memory].map { $0.loadState })
    }

    /// True when a file has nothing to show and its last load failed.
    private var loadFailed: Bool { failure != nil }

    private var failureText: String { failure ?? "" }

    private var retry: MaxStateAction {
        MaxStateAction(
            title: localized("Try again", table: "Shared"),
            isRunning: identity.working || soul.working || memory.working
        ) {
            Task { await loadAll() }
        }
    }

    /// Opens IDENTITY.md in the shared viewer in one tap: the About
    /// note, the Edit capsule and the more menu live there.
    private var editButton: some View {
        Button {
            tappedAt = Date()
            viewing = identity
        } label: {
            HStack(spacing: 8) {
                MaxIcon.pencil.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.text("Edit", style: .rowTitle)
            }
            .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget)
            .maxGlassSurface(Capsule(), fill: .surfaceMuted)
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(identity.document == nil || identity.working || (identity.conflict && !identity.editing))
        .opacity(identity.document == nil ? 0.4 : 1)
        .accessibilityLabel("Edit Identity")
    }

    private func card(session: MemoryDocumentSession) -> some View {
        MemoryCardView(
            file: session.file,
            updatedAt: session.document?.updatedAt,
            isLoading: session.document == nil && session.issue == nil,
            accessibilityText: memoryCardAccessibilityText(
                file: session.file, content: session.document?.content,
                issue: session.issue, updatedAt: session.document?.updatedAt,
                now: Date(), calendar: .current, locale: .current
            )
        ) {
            tappedAt = Date()
            viewing = session
        }
    }
}
