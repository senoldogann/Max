import MaxKit
import SwiftUI

/// The inspector's Soul and Memory panel: the iPhone's two image cards, the shared MaxKit
/// `MemoryCardView`, stacked in the narrow column. A card opens the shared editor in a sheet on the
/// same session, so a save updates the card behind it.
struct MemoryInspector: View {
    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?

    init(client: MaxClient) {
        _soul = State(initialValue: MemoryDocumentSession(file: .soul, client: client))
        _memory = State(initialValue: MemoryDocumentSession(file: .memory, client: client))
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 12) {
                card(session: soul)
                card(session: memory)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .task { await loadBoth() }
        .sheet(item: $viewing) { session in
            MemoryDocumentSheet(session: session)
        }
    }

    private func loadBoth() async {
        async let soulLoad: Void = soul.load()
        async let memoryLoad: Void = memory.load()
        _ = await (soulLoad, memoryLoad)
    }

    private func card(session: MemoryDocumentSession) -> some View {
        MemoryCardView(
            file: session.file,
            updatedAt: session.document?.updatedAt,
            isLoading: session.document == nil && session.issue == nil,
            accessibilityText: session.file.title
        ) {
            viewing = session
        }
    }
}
