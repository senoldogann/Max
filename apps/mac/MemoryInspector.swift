import MaxKit
import SwiftUI

/// The inspector's Identity, Soul and Memory panel: the three compact cards, the shared MaxKit
/// `MemoryCardView` the iPhone profile shows for Soul and Memory, stacked in the narrow column.
/// A card opens the shared editor in a sheet on the same session, so a save updates the card
/// behind it. A load that fails dims the cards and offers a retry under them, as the iPhone
/// profile does; an engine without IDENTITY.md yet does not count as a failure.
/// Above the cards, the assistant's name from IDENTITY.md with the same rename
/// pencil as the iPhone profile, on the same MaxKit rename (review-423).
struct MemoryInspector: View {
    @Environment(\.scenePhase) private var scenePhase
    /// Owned by the root, not this panel: closing the inspector,
    /// switching its segment or going offline removes this view, and
    /// the draft being edited must survive all three (task 728).
    let documents: MemoryDocumentsSession
    private var soul: MemoryDocumentSession { documents.soul }
    private var memory: MemoryDocumentSession { documents.memory }
    @State private var identity: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?
    /// When the card was tapped, for the open-time log (task 853).
    @State private var tappedAt: Date?
    private let client: MaxClient
    @State private var renaming = false
    @State private var renameDraft = ""

    init(documents: MemoryDocumentsSession, client: MaxClient) {
        self.documents = documents
        self.client = client
        _identity = State(initialValue: MemoryDocumentSession(file: .identity, client: client))
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 12) {
                nameRow
                VStack(spacing: 12) {
                    card(session: identity)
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
                RecentMemoryChangesView(client: client)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .task { await loadAll() }
        .onChange(of: scenePhase) { _, phase in
            // A run may have changed SOUL.md while Max was not the
            // active app, the change the phone's soul_changed push
            // announced, or IDENTITY.md through an approved change: reload
            // each when the app becomes active, unless a draft is being
            // edited, whose text a load would replace. The iPhone segment
            // reloads the same way (review-423).
            guard phase == .active else { return }
            for session in [identity, soul] where !session.editing {
                Task { await session.load() }
            }
        }
        .alert(String(localized: "Rename"), isPresented: $renaming) {
            TextField(String(localized: "Name"), text: $renameDraft)
            Button(String(localized: "Cancel"), role: .cancel) {}
            Button(String(localized: "Save")) { saveRename() }
        }
        .sheet(item: $viewing) { session in
            MemoryDocumentSheet(session: session)
                .accessibilityIdentifier("memory-viewer-\(session.file.rawValue)")
                .onAppear { logMemoryViewerOpen(file: session.file, tappedAt: tappedAt) }
        }
    }

    /// The name IDENTITY.md carries, or the seeded name while it loads or
    /// when its Name line is blank, as the iPhone profile shows it.
    private var assistantName: String {
        identity.document.flatMap { identityName(content: $0.content) } ?? "Max"
    }

    /// The name, its rename pencil and, under them, why a rename did not land.
    private var nameRow: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                MaxTheme.verbatim(assistantName, style: .rowTitle)
                    .lineLimit(1)
                Button {
                    renameDraft = assistantName
                    renaming = true
                } label: {
                    MaxIcon.pencil.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 14, height: 14)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .frame(width: 28, height: 28)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                // Off while a conflict is unresolved, as on the iPhone.
                .disabled(!identity.renameEnabled)
                .help(String(localized: "Rename"))
                .accessibilityLabel(String(localized: "Rename"))
                .accessibilityIdentifier("inspector-identity-rename")
                Spacer(minLength: 0)
            }
            IdentityNameNotice(session: identity)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A rename that does not land says why under the name; a conflict is
    /// retried once on the reloaded file (`MemoryDocumentSession.rename`).
    private func saveRename() {
        let name = renameDraft
        Task { await identity.rename(to: name) }
    }

    private func loadAll() async {
        async let identityLoad: Void = identity.load()
        async let soulLoad: Void = soul.load()
        async let memoryLoad: Void = memory.load()
        _ = await (identityLoad, soulLoad, memoryLoad)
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
