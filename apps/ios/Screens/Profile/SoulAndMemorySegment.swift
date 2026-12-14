import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: the assistant's name, an
/// Edit capsule for SOUL.md, and the two 4:3 image cards. Each card is the
/// shared MaxKit `MemoryCardView`, the same one the Mac inspector shows.
/// Edit opens SOUL.md's editor page straight away; tapping a card opens the
/// shared MaxKit viewer. Both run on the segment's session, so a save
/// updates the card behind them.
struct SoulAndMemorySegment: View {

    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?
    @State private var editing: MemoryDocumentSession?

    init(client: MaxClient) {
        _soul = State(initialValue: MemoryDocumentSession(file: .soul, client: client))
        _memory = State(initialValue: MemoryDocumentSession(file: .memory, client: client))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                // 22 semibold in the reference, which is profileName;
                // the rowTitle token is 17 semibold.
                MaxTheme.text("Max", style: .profileName)
                editButton
                HStack(alignment: .top, spacing: 12) {
                    card(session: soul)
                    card(session: memory)
                }
                .opacity(loadFailed ? 0.5 : 1)
                if loadFailed {
                    MaxStateView(
                        icon: .alert, title: "Couldn’t load Soul and Memory",
                        failure: failureText, action: retry
                    )
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task { await loadBoth() }
        .sheet(item: $viewing) { session in
            MemoryDocumentEditor(session: session) { viewing = nil }
                .background(MaxTheme.ColorToken.background.color)
        }
        .sheet(item: $editing) { session in
            MemoryDocumentEditPage(session: session) { editing = nil }
                .background(MaxTheme.ColorToken.background.color)
                .interactiveDismissDisabled(session.editing || session.working)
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
        MaxStateAction(title: "Try again", isRunning: soul.working || memory.working) {
            Task { await loadBoth() }
        }
    }

    /// Opens SOUL.md's editor in one tap: the label says what it does.
    private var editButton: some View {
        Button {
            soul.beginEdit()
            editing = soul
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
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(soul.document == nil || soul.working)
        .opacity(soul.document == nil ? 0.4 : 1)
        .accessibilityLabel("Edit Soul")
    }

    private func card(session: MemoryDocumentSession) -> some View {
        MemoryCardView(
            file: session.file,
            updatedAt: session.document?.updatedAt,
            isLoading: session.document == nil && session.issue == nil,
            accessibilityText: accessibilityLabel(session: session)
        ) {
            viewing = session
        }
    }

    private func updatedText(session: MemoryDocumentSession) -> String? {
        guard let document = session.document else { return nil }
        return memoryUpdatedText(
            updatedAt: document.updatedAt, now: Date(), calendar: .current, locale: .current
        )
    }

    private func accessibilityLabel(session: MemoryDocumentSession) -> String {
        var parts = [session.file.title]
        if let document = session.document {
            parts.append(memoryFirstLine(content: document.content))
        } else if let issue = session.issue {
            parts.append(issue)
        }
        if let updated = updatedText(session: session) {
            parts.append(updated)
        }
        return parts.joined(separator: ". ")
    }
}
