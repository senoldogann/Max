import SwiftUI
import MaxKit

/// Library: the "Files | Media" segmented capsule and the file rows with a document glyph tile.
///
/// The top chrome comes from the root view, as toolbar items.
struct LibraryScreen: View {

    enum Segment: String, CaseIterable, Identifiable {
        case files = "Files"
        case media = "Media"

        var id: String { rawValue }

        /// The segment as the owner reads it, from the app catalog.
        var label: String {
            switch self {
            case .files: return String(localized: "Files")
            case .media: return String(localized: "Media")
            }
        }
    }

    @State private var segment: Segment = .files

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.sectionGap) {
                MaxTheme.text("Library", style: .screenTitle)
                segmentedBar
                rows
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.sectionGap)
        }
        .scrollIndicators(.hidden)
        .background(MaxTheme.ColorToken.background.color)
    }

    private var segmentedBar: some View {
        HStack(spacing: 4) {
            ForEach(Segment.allCases) { option in
                Button {
                    segment = option
                } label: {
                    MaxTheme.verbatim(
                        option.label,
                        style: .namePill,
                        color: segment == option ? .textPrimary : .textSecondary
                    )
                        .padding(.horizontal, 16)
                        .padding(.vertical, 8)
                        .frame(maxWidth: .infinity)
                        .background {
                            if segment == option {
                                Capsule().fill(MaxTheme.ColorToken.surface.color)
                            }
                        }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(option.label)
                .accessibilityAddTraits(segment == option ? [.isSelected] : [])
            }
        }
        .padding(4)
        .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
    }

    private var rows: some View {
        VStack(spacing: 0) {
            ForEach(items) { item in
                LibraryRow(item: item)
                if item.id != items.last?.id {
                    RowDivider()
                }
            }
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private var items: [SampleData.FileItem] {
        segment == .files ? SampleData.files : SampleData.media
    }
}

/// One library row: the document glyph tile, the name, the type caption and the options button.
struct LibraryRow: View {

    let item: SampleData.FileItem

    var body: some View {
        HStack(spacing: 12) {
            glyphTile
            VStack(alignment: .leading, spacing: 4) {
                MaxTheme.verbatim(item.name, style: .rowTitle)
                MaxTheme.verbatim(item.kind, style: .caption)
            }
            Spacer(minLength: 8)
            Button {
                // The file actions land with the library API.
            } label: {
                MaxIcon.more.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 20, height: 20)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Options for \(item.name)")
        }
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .padding(.vertical, MaxTheme.Spacing.listRowVertical)
    }

    private var glyphTile: some View {
        MaxIcon.fileText.image
            .renderingMode(.template)
            .resizable()
            .scaledToFit()
            .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .frame(width: MaxTheme.Spacing.rowIconColumn, height: MaxTheme.Spacing.rowIconColumn)
            .background(
                MaxTheme.ColorToken.surfaceMuted.color,
                in: RoundedRectangle(cornerRadius: 12, style: .continuous)
            )
            .accessibilityHidden(true)
    }
}
