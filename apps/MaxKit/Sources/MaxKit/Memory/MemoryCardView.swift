import SwiftUI

/// An Identity, Soul or Memory image card: a grainy gradient made in code, with the document's title, subtitle,
/// updated date and glyph. Shared by the iPhone profile and the Mac inspector, so both read the same.
///
/// `updatedAt` is the loaded document's `updated_at`; while `isLoading` is true a placeholder date holds
/// its place, and once a load failed (`isLoading` false, no date) the card shows none.
public struct MemoryCardView: View {
    private let file: MemoryDocumentFile
    private let updatedAt: String?
    private let isLoading: Bool
    private let accessibilityText: String
    private let open: () -> Void

    public init(
        file: MemoryDocumentFile, updatedAt: String?, isLoading: Bool, accessibilityText: String,
        open: @escaping () -> Void
    ) {
        self.file = file
        self.updatedAt = updatedAt
        self.isLoading = isLoading
        self.accessibilityText = accessibilityText
        self.open = open
    }

    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
    }

    public var body: some View {
        let palette = memoryCardPalette(for: file)
        Button(action: open) {
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(file.title, style: .cardTitle)
                MaxTheme.verbatim(memoryCardSubtitle(for: file, locale: .current), style: .cardMeta)
                    .opacity(memoryCardMetaOpacity)
                Spacer(minLength: 8)
                HStack(alignment: .bottom) {
                    date
                    Spacer(minLength: 8)
                    memoryCardIcon(for: file).image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(
                            width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize
                        )
                        .foregroundStyle(MaxTheme.ColorToken.cardText.color.opacity(0.5))
                        .accessibilityHidden(true)
                }
            }
            .padding(MaxTheme.Spacing.screenMargin)
            .frame(maxWidth: .infinity)
            .aspectRatio(4 / 3, contentMode: .fit)
            .background {
                shape
                    .fill(gradient(palette))
                    .overlay { MemoryCardGrain(seed: palette.grainSeed).clipShape(shape) }
            }
            .contentShape(shape)
        }
        .buttonStyle(MaxPressedOpacityStyle())
        .accessibilityLabel(accessibilityText)
        .accessibilityIdentifier(memoryCardAccessibilityIdentifier(for: file))
    }

    private func gradient(_ palette: MemoryCardPalette) -> LinearGradient {
        LinearGradient(
            stops: palette.stops.map {
                Gradient.Stop(color: $0.token.color, location: $0.location)
            },
            startPoint: .topLeading, endPoint: .bottomTrailing
        )
    }

    /// The updated date; a placeholder shape of the same width while the file loads, and nothing once
    /// a load failed or the date does not parse.
    @ViewBuilder
    private var date: some View {
        if let updatedAt, let text = memoryCardDateText(updatedAt: updatedAt, calendar: .current) {
            MaxTheme.verbatim(text, style: .cardMeta)
                .opacity(memoryCardMetaOpacity)
        } else if isLoading {
            MaxTheme.verbatim("00.00.00", style: .cardMeta)
                .redacted(reason: .placeholder)
                .opacity(memoryCardMetaOpacity)
                .accessibilityHidden(true)
        }
    }
}

/// A fine deterministic grain over a card gradient, drawn in code so no image asset is needed: light and
/// dark specks at 8%, dense enough to read as texture. The seed keeps the pattern stable between redraws.
struct MemoryCardGrain: View {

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
                let shade = index % 2 == 0
                    ? MaxTheme.ColorToken.cardGrainLight.color
                    : MaxTheme.ColorToken.cardGrainDark.color
                context.fill(
                    Path(CGRect(x: x, y: y, width: 1.2, height: 1.2)),
                    with: .color(shade.opacity(0.08))
                )
            }
        }
        .accessibilityHidden(true)
    }
}
