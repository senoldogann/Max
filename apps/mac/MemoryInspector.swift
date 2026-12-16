import MaxKit
import SwiftUI

/// The inspector's Soul and Memory panel: the iPhone's two compact cards, the shared MaxKit
/// `MemoryCardView`, stacked in the narrow column. A card opens the shared editor in a sheet on the
/// same session, so a save updates the card behind it. A load that fails dims the cards and offers
/// a retry under them, as the iPhone profile does.
struct MemoryInspector: View {
    @Environment(\.scenePhase) private var scenePhase
    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?
    private let client: MaxClient

    init(client: MaxClient) {
        _soul = State(initialValue: MemoryDocumentSession(file: .soul, client: client))
        _memory = State(initialValue: MemoryDocumentSession(file: .memory, client: client))
        self.client = client
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 12) {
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
                RecentMemoryChangesView(client: client)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .task { await loadBoth() }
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
                .accessibilityIdentifier("memory-viewer-\(session.file.rawValue)")
        }
    }

    private func loadBoth() async {
        async let soulLoad: Void = soul.load()
        async let memoryLoad: Void = memory.load()
        _ = await (soulLoad, memoryLoad)
    }

    /// True when a file has nothing to show and its last load failed.
    private var loadFailed: Bool {
        [soul, memory].contains { $0.document == nil && $0.issue != nil && !$0.working }
    }

    /// The first failed file's reason, in the owner's words.
    private var failureText: String {
        [soul, memory].compactMap { $0.document == nil ? $0.issue : nil }.first ?? ""
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: localized("Try again", table: "Shared"), isRunning: soul.working || memory.working) {
            Task { await loadBoth() }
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
