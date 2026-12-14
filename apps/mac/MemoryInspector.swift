import MaxKit
import SwiftUI

/// The inspector's Identity, Soul and Memory panel: one row per document on a
/// `surface` card, each with its glyph, its name and what it holds. A row
/// opens the shared editor in a sheet.
///
/// `docs/design.md` draws these as the iPhone's two image cards; those live
/// in the iOS target today, and join this panel once they move to MaxKit.
struct MemoryInspector: View {
    let client: MaxClient
    @State private var selectedFile: MemoryDocumentFile?

    var body: some View {
        ScrollView {
            VStack(spacing: 0) {
                ForEach(MemoryDocumentFile.allCases) { file in
                    row(file)
                    if file != MemoryDocumentFile.allCases.last {
                        Divider()
                            .overlay(MaxTheme.ColorToken.separator.color)
                            .padding(.leading, 52)
                    }
                }
            }
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: 12, style: .continuous)
            )
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .sheet(item: $selectedFile) { file in
            MemoryDocumentSheet(file: file, client: client)
        }
    }

    private func row(_ file: MemoryDocumentFile) -> some View {
        Button {
            selectedFile = file
        } label: {
            HStack(alignment: .top, spacing: 12) {
                icon(for: file).image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 18, height: 18)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: 28, height: 28)
                    .background(
                        MaxTheme.ColorToken.surfaceMuted.color,
                        in: RoundedRectangle(cornerRadius: 8, style: .continuous)
                    )
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(file.title, style: .rowTitle)
                    MaxTheme.verbatim(file.about, style: .caption)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                MaxIcon.disclosure.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 12, height: 12)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .padding(.top, 8)
                    .accessibilityHidden(true)
            }
            .padding(12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the document")
    }

    /// The iPhone cards' glyphs, as outlines: a fingerprint for the
    /// identity, a heart for who Max is, a speech bubble for what Max knows.
    private func icon(for file: MemoryDocumentFile) -> MaxIcon {
        switch file {
        case .identity: return .fingerprint
        case .soul: return .heart
        case .memory: return .chat
        case .unknown: return .chat
        }
    }
}
