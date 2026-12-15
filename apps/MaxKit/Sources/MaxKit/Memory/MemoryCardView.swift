import SwiftUI

/// A compact Identity, Soul or Memory document row shared by the iPhone profile and the Mac inspector.
/// The document's palette accents the glyph; the title, subtitle and date sit on the shared surface.
///
/// `updatedAt` is the loaded document's `updated_at`; while `isLoading` is true a placeholder date holds
/// its place, and once a load failed (`isLoading` false, no date) the card shows none.
public struct MemoryCardView: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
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
        RoundedRectangle(cornerRadius: MaxTheme.Radius.compactCard, style: .continuous)
    }

    public var body: some View {
        let palette = memoryCardPalette(for: file)
        Button(action: open) {
            HStack(spacing: 12) {
                memoryCardIcon(for: file).image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.cardText.color)
                    .frame(width: MaxTheme.Spacing.rowIconColumn, height: MaxTheme.Spacing.rowIconColumn)
                    .background(gradient(palette), in: RoundedRectangle(cornerRadius: 12))
                    .accessibilityHidden(true)
                let labels = dynamicTypeSize.isAccessibilitySize
                    ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
                    : AnyLayout(HStackLayout(spacing: 8))
                labels {
                    VStack(alignment: .leading, spacing: 2) {
                        MaxTheme.verbatim(file.title, style: .rowTitle)
                        MaxTheme.verbatim(
                            memoryCardSubtitle(for: file, locale: .current), style: .rowSubtitle
                        )
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    date.fixedSize(horizontal: true, vertical: false)
                }
                MaxIcon.disclosure.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 13)
            .frame(maxWidth: .infinity, minHeight: MaxTheme.Spacing.minTouchTarget, alignment: .leading)
            .background(MaxTheme.ColorToken.surface.color, in: shape)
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
            MaxTheme.verbatim(text, style: .cardMeta, color: .textSecondary)
        } else if isLoading {
            MaxTheme.verbatim("00.00.00", style: .cardMeta, color: .textSecondary)
                .redacted(reason: .placeholder)
                .accessibilityHidden(true)
        }
    }
}
