import MaxKit
import SwiftUI

/// The inspector's Identity, Soul and Memory panel: the three image cards, the shared MaxKit
/// `MemoryCardView` the iPhone profile shows for Soul and Memory, stacked in the narrow column.
/// A card opens the shared editor in a sheet on the same session, so a save updates the card
/// behind it. A load that fails dims the cards and offers a retry under them, as the iPhone
/// profile does; an engine without IDENTITY.md yet does not count as a failure.
struct MemoryInspector: View {
    @Environment(\.scenePhase) private var scenePhase
    @State private var identity: MemoryDocumentSession
    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?

    init(client: MaxClient) {
        _identity = State(initialValue: MemoryDocumentSession(file: .identity, client: client))
        _soul = State(initialValue: MemoryDocumentSession(file: .soul, client: client))
        _memory = State(initialValue: MemoryDocumentSession(file: .memory, client: client))
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 12) {
                VStack(spacing: 12) {
                    card(session: identity)
                    card(session: soul)
                    card(session: memory)
                }
                .opacity(loadFailed ? 0.5 : 1)
                if loadFailed {
                    MaxStateView(
                        icon: .alert, title: localized("Couldn’t load Soul and Memory"),
                        failure: failureText, action: retry
                    )
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .task { await loadAll() }
        .onChange(of: scenePhase) { _, phase in
            // A run may have changed SOUL.md while Max was not the
            // active app, the change the phone's soul_changed push
            // announced: reload it when the app becomes active, unless
            // a draft is being edited, whose text a load would replace.
            // The iPhone segment reloads the same way.
            if phase == .active, !soul.editing {
                Task { await soul.load() }
            }
        }
        .sheet(item: $viewing) { session in
            MemoryDocumentSheet(session: session)
        }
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
            title: localized("Try again"),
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
            viewing = session
        }
    }
}
