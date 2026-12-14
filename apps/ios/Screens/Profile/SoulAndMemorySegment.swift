import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: the assistant's name
/// from IDENTITY.md with its rename pencil, an Edit capsule that opens
/// IDENTITY.md in the shared viewer, and the two 4:3 image cards. Each
/// card is a grainy gradient made in code, with the document's title,
/// subtitle and updated date. Tapping a card opens the shared MaxKit
/// viewer. All run on the segment's sessions, so a save updates what is
/// behind them, and the name and the file stay one source.
struct SoulAndMemorySegment: View {

    @State private var identity: MemoryDocumentSession
    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var viewing: MemoryDocumentSession?
    @State private var renaming = false
    @State private var renameDraft = ""

    init(client: MaxClient) {
        _identity = State(initialValue: MemoryDocumentSession(file: .identity, client: client))
        _soul = State(initialValue: MemoryDocumentSession(file: .soul, client: client))
        _memory = State(initialValue: MemoryDocumentSession(file: .memory, client: client))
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
                editButton
                HStack(alignment: .top, spacing: 12) {
                    card(
                        session: soul, subtitle: String(localized: "Who Max is"), icon: .heartFilled,
                        gradient: Self.soulGradient, grainSeed: 0x9E3779B97F4A7C15
                    )
                    card(
                        session: memory, subtitle: String(localized: "What Max knows"), icon: .chatFilled,
                        gradient: Self.memoryGradient, grainSeed: 0xC2B2AE3D27D4EB4F
                    )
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
        .task { await loadAll() }
        .alert(String(localized: "Rename"), isPresented: $renaming) {
            TextField(String(localized: "Name"), text: $renameDraft)
            Button(String(localized: "Cancel"), role: .cancel) {}
            Button(String(localized: "Save")) { saveRename() }
        }
        .sheet(item: $viewing) { session in
            MemoryDocumentEditor(session: session) { viewing = nil }
                .background(MaxTheme.ColorToken.background.color)
        }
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
        .disabled(identity.document == nil || identity.working)
        .accessibilityLabel("Rename")
    }

    private func saveRename() {
        let name = renameDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, let document = identity.document else { return }
        identity.draft = withIdentityName(content: document.content, name: name)
        Task { await identity.save() }
    }

    /// True when a file has nothing to show and its last load failed.
    private var loadFailed: Bool {
        [identity, soul, memory].contains {
            !$0.unsupported && $0.document == nil && $0.issue != nil && !$0.working
        }
    }

    /// The first failed file's reason, in the owner's words.
    private var failureText: String {
        [identity, soul, memory].compactMap { $0.document == nil ? $0.issue : nil }.first ?? ""
    }

    private var retry: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: identity.working || soul.working || memory.working) {
            Task { await loadAll() }
        }
    }

    /// The card gradients are content colors, not theme tokens: a dusty
    /// rose for Soul and an olive green for Memory. Even the lightest stop
    /// keeps the white card text above 4.5:1.
    private static let soulGradient = LinearGradient(
        colors: [
            Color(red: 0.369, green: 0.275, blue: 0.314),
            Color(red: 0.490, green: 0.353, blue: 0.400),
            Color(red: 0.549, green: 0.420, blue: 0.478),
        ],
        startPoint: .topLeading, endPoint: .bottomTrailing
    )

    private static let memoryGradient = LinearGradient(
        stops: [
            Gradient.Stop(color: Color(red: 0.247, green: 0.275, blue: 0.149), location: 0),
            Gradient.Stop(color: Color(red: 0.337, green: 0.376, blue: 0.184), location: 0.55),
            Gradient.Stop(color: Color(red: 0.431, green: 0.471, blue: 0.220), location: 1),
        ],
        startPoint: .topLeading, endPoint: .bottomTrailing
    )

    /// Opens IDENTITY.md in the shared viewer in one tap: the About
    /// note, the Edit capsule and the more menu live there.
    private var editButton: some View {
        Button {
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
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .disabled(identity.document == nil || identity.working)
        .opacity(identity.document == nil ? 0.4 : 1)
        .accessibilityLabel("Edit Identity")
    }

    private func card(
        session: MemoryDocumentSession, subtitle: String, icon: MaxIcon,
        gradient: LinearGradient, grainSeed: UInt64
    ) -> some View {
        Button {
            viewing = session
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(session.file.title, style: .cardTitle)
                MaxTheme.verbatim(subtitle, style: .cardMeta)
                    .opacity(0.85)
                Spacer(minLength: 8)
                HStack(alignment: .bottom) {
                    cardDate(session: session)
                    Spacer(minLength: 8)
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(
                            width: MaxTheme.Spacing.rowIconSize,
                            height: MaxTheme.Spacing.rowIconSize
                        )
                        .foregroundStyle(
                            MaxTheme.ColorToken.cardText.color.opacity(0.5)
                        )
                        .accessibilityHidden(true)
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity)
            .aspectRatio(4 / 3, contentMode: .fit)
            .background {
                RoundedRectangle(
                    cornerRadius: MaxTheme.Radius.imageCard, style: .continuous
                )
                .fill(gradient)
                .overlay {
                    CardGrain(seed: grainSeed)
                        .clipShape(
                            RoundedRectangle(
                                cornerRadius: MaxTheme.Radius.imageCard,
                                style: .continuous
                            )
                        )
                }
            }
            .contentShape(
                RoundedRectangle(
                    cornerRadius: MaxTheme.Radius.imageCard, style: .continuous
                )
            )
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(accessibilityLabel(session: session))
    }

    /// The updated date; a placeholder shape of the same width while the
    /// file loads, and nothing once a load failed or the date does not parse.
    @ViewBuilder
    private func cardDate(session: MemoryDocumentSession) -> some View {
        if let document = session.document,
            let date = memoryCardDateText(updatedAt: document.updatedAt, calendar: .current)
        {
            MaxTheme.verbatim(date, style: .cardMeta)
                .opacity(0.85)
        } else if session.issue == nil {
            MaxTheme.verbatim("00.00.00", style: .cardMeta)
                .redacted(reason: .placeholder)
                .opacity(0.85)
                .accessibilityHidden(true)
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

/// A fine deterministic grain over a card gradient, drawn in code so no
/// image asset is needed: light and dark specks at 8%, dense enough to read
/// as texture. The seed keeps the pattern stable between redraws.
private struct CardGrain: View {

    let seed: UInt64

    var body: some View {
        Canvas { context, size in
            var state = seed
            func next() -> Double {
                state = state &* 6364136223846793005 &+ 1442695040888963407
                return Double((state >> 33) % 10_000) / 10_000
            }
            for index in 0..<2500 {
                let x = next() * size.width
                let y = next() * size.height
                let shade = index % 2 == 0 ? Color.white : Color.black
                context.fill(
                    Path(CGRect(x: x, y: y, width: 1.2, height: 1.2)),
                    with: .color(shade.opacity(0.08))
                )
            }
        }
        .accessibilityHidden(true)
    }
}
