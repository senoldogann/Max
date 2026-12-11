import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: the assistant's name,
/// an Edit capsule for SOUL.md, and the two 4:3 image cards. Each
/// card is a grainy gradient made in code, with the document's title,
/// subtitle and updated date. Tapping a card opens the shared MaxKit
/// editor in a sheet, on the same session, so a save updates the card
/// behind it.
struct SoulAndMemorySegment: View {

    @State private var soul: MemoryDocumentSession
    @State private var memory: MemoryDocumentSession
    @State private var selected: MemoryDocumentSession?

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
                    card(
                        session: soul, subtitle: String(localized: "Who Max is"), icon: .heartFilled,
                        gradient: Self.soulGradient, grainSeed: 0x9E3779B97F4A7C15
                    )
                    card(
                        session: memory, subtitle: String(localized: "What Max knows"), icon: .chatFilled,
                        gradient: Self.memoryGradient, grainSeed: 0xC2B2AE3D27D4EB4F
                    )
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .task {
            async let soulLoad: Void = soul.load()
            async let memoryLoad: Void = memory.load()
            _ = await (soulLoad, memoryLoad)
        }
        .sheet(item: $selected) { session in
            MemoryDocumentEditor(session: session) { selected = nil }
                .background(MaxTheme.ColorToken.background.color)
        }
    }

    /// The card gradients are content colors, not theme tokens: a
    /// dusty rose for Soul and an olive green for Memory.
    private static let soulGradient = LinearGradient(
        colors: [
            Color(red: 0.55, green: 0.42, blue: 0.48),
            Color(red: 0.76, green: 0.54, blue: 0.60),
            Color(red: 0.89, green: 0.71, blue: 0.75),
        ],
        startPoint: .topLeading, endPoint: .bottomTrailing
    )

    private static let memoryGradient = LinearGradient(
        stops: [
            Gradient.Stop(color: Color(red: 0.38, green: 0.42, blue: 0.27), location: 0),
            Gradient.Stop(color: Color(red: 0.55, green: 0.59, blue: 0.36), location: 0.55),
            Gradient.Stop(color: Color(red: 0.78, green: 0.80, blue: 0.53), location: 1),
        ],
        startPoint: .topLeading, endPoint: .bottomTrailing
    )

    private var editButton: some View {
        Button {
            selected = soul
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
            .frame(maxWidth: .infinity)
            .padding(.vertical, 12)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Edit Soul")
    }

    private func card(
        session: MemoryDocumentSession, subtitle: String, icon: MaxIcon,
        gradient: LinearGradient, grainSeed: UInt64
    ) -> some View {
        Button {
            selected = session
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(session.file.title, style: .cardTitle)
                MaxTheme.verbatim(subtitle, style: .cardMeta)
                    .opacity(0.7)
                Spacer(minLength: 8)
                HStack(alignment: .bottom) {
                    MaxTheme.verbatim(cardDate(session: session), style: .cardMeta)
                        .opacity(0.7)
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
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel(session: session))
    }

    private func cardDate(session: MemoryDocumentSession) -> String {
        if let document = session.document {
            return memoryCardDateText(
                updatedAt: document.updatedAt, calendar: .current
            ) ?? ""
        }
        return session.issue == nil
            ? String(localized: "Loading") : String(localized: "Unavailable")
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

/// A subtle deterministic grain over a card gradient, drawn in code
/// so no image asset is needed. The seed keeps the pattern stable
/// between redraws.
private struct CardGrain: View {

    let seed: UInt64

    var body: some View {
        Canvas { context, size in
            var state = seed
            func next() -> Double {
                state = state &* 6364136223846793005 &+ 1442695040888963407
                return Double((state >> 33) % 10_000) / 10_000
            }
            for index in 0..<900 {
                let x = next() * size.width
                let y = next() * size.height
                let shade = index % 2 == 0 ? Color.white : Color.black
                context.fill(
                    Path(CGRect(x: x, y: y, width: 1.2, height: 1.2)),
                    with: .color(shade.opacity(0.05))
                )
            }
        }
        .accessibilityHidden(true)
    }
}
