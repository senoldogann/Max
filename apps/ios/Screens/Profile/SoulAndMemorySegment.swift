import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: the assistant's name, an
/// Edit capsule for SOUL.md, and the two compact cards. Each card is the
/// shared MaxKit `MemoryCardView`, the same one the Mac inspector shows.
/// Edit opens SOUL.md's editor page straight away; tapping a card opens the
/// shared MaxKit viewer. Both run on the segment's session, so a save
/// updates the card behind them.
struct SoulAndMemorySegment: View {

    @Environment(\.scenePhase) private var scenePhase
    /// Owned by the profile sheet, not this segment: switching
    /// segments or going offline removes this view, and the draft
    /// being edited must survive both (task 728).
    let documents: MemoryDocumentsSession
    private var soul: MemoryDocumentSession { documents.soul }
    private var memory: MemoryDocumentSession { documents.memory }
    @State private var viewing: MemoryDocumentSession?
    @State private var editing: MemoryDocumentSession?
    /// A tapped soul_changed push asked for SOUL.md itself, so the shared
    /// viewer opens once the reload lands (task 276).
    private let opensSOULFile: Bool
    /// One tap opens one viewer: a reload later, or a scene change, does not
    /// open it again over what the owner is reading.
    @State private var openedAnnouncedSOUL = false

    init(documents: MemoryDocumentsSession, opensSOULFile: Bool = false) {
        self.documents = documents
        self.opensSOULFile = opensSOULFile
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                // 22 semibold in the reference, which is profileName;
                // the rowTitle token is 17 semibold.
                MaxTheme.text("Max", style: .profileName)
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
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task {
            await loadBoth()
            openAnnouncedSOUL()
        }
        .onChange(of: scenePhase) { _, phase in
            // A run may have changed SOUL.md while Max was away, which
            // is what the soul_changed push announced: reload it when
            // the app becomes active, unless a draft is being edited,
            // whose text a load would replace.
            if phase == .active, !soul.editing {
                Task { await soul.load() }
            }
        }
        .sheet(item: $viewing) { session in
            MemoryDocumentEditor(session: session) { viewing = nil }
                .background(MaxTheme.ColorToken.background.color)
                .accessibilityIdentifier("memory-viewer-\(session.file.rawValue)")
        }
        .sheet(item: $editing) { session in
            MemoryDocumentEditPage(session: session) { editing = nil }
                .background(MaxTheme.ColorToken.background.color)
                .interactiveDismissDisabled(session.editing || session.working)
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
            .maxGlassSurface(Capsule(), fill: .surfaceMuted)
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(soul.document == nil || soul.working || (soul.conflict && !soul.editing))
        .opacity(soul.document == nil ? 0.4 : 1)
        .accessibilityLabel("Edit Soul")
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
