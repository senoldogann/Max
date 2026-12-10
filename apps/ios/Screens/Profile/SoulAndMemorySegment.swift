import SwiftUI
import MaxKit

/// The profile sheet's Soul and Memory segment: two 60 pt rows, Soul
/// and Memory, each with the document's first line and updated time.
/// Tapping a row opens the shared MaxKit editor in a sheet, on the
/// same session, so a save updates the row behind it.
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
            VStack(spacing: 0) {
                row(session: soul, icon: .heart)
                RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
                row(session: memory, icon: .fingerprint)
            }
            .background(
                MaxTheme.ColorToken.surface.color,
                in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
            )
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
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

    private func row(session: MemoryDocumentSession, icon: MaxIcon) -> some View {
        Button {
            selected = session
        } label: {
            HStack(spacing: 12) {
                icon.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(
                        width: MaxTheme.Spacing.rowIconSize,
                        height: MaxTheme.Spacing.rowIconSize
                    )
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.text(session.file.title, style: .rowTitle)
                    subtitle(session: session)
                }
                Spacer(minLength: 8)
                if let updated = updatedText(session: session) {
                    MaxTheme.text(updated, style: .caption, color: .textSecondary)
                        .lineLimit(1)
                }
                MaxIcon.disclosure.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 16, height: 16)
                    .foregroundStyle(MaxTheme.ColorToken.textTertiary.color)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .frame(height: 60)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel(session: session))
    }

    @ViewBuilder
    private func subtitle(session: MemoryDocumentSession) -> some View {
        if let document = session.document {
            MaxTheme.text(
                memoryFirstLine(content: document.content),
                style: .rowSubtitle, color: .textSecondary
            )
            .lineLimit(1)
        } else if let issue = session.issue {
            MaxTheme.text(issue, style: .rowSubtitle, color: .destructive)
                .lineLimit(1)
        } else {
            MaxTheme.text("Loading…", style: .rowSubtitle, color: .textSecondary)
                .lineLimit(1)
        }
    }

    private func updatedText(session: MemoryDocumentSession) -> String? {
        guard let document = session.document else { return nil }
        return memoryUpdatedText(
            updatedAt: document.updatedAt, now: Date(), calendar: .current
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
