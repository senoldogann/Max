import Foundation
import SwiftUI

/// The Soul and Memory document editor: the file's name, its "About this
/// file" note, the rendered Markdown, and Edit / Cancel / Save.
///
/// Shared by the Mac inspector sheet and the iOS profile segment. Each
/// target adds only its own chrome around it (the Mac's sheet size);
/// `onDone` closes the sheet. All state lives in the session, which
/// loads when the editor appears.
public struct MemoryDocumentEditor: View {
    @Bindable private var session: MemoryDocumentSession
    private let onDone: () -> Void

    public init(session: MemoryDocumentSession, onDone: @escaping () -> Void) {
        self.session = session
        self.onDone = onDone
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            header
            about
            if let issue = session.issue {
                notice(issue)
            }
            if session.editing {
                TextEditor(text: $session.draft)
                    .font(MaxTheme.TextStyle.code.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityLabel("Markdown text")
                    .disabled(session.working)
            } else if let document = session.document {
                MemoryMarkdown(content: document.content)
            } else if session.working {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Spacer()
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .interactiveDismissDisabled(session.editing || session.working)
        .task { await session.load() }
    }

    private var header: some View {
        HStack {
            MaxTheme.text(session.file.name, style: .profileName, color: .textPrimary)
            Spacer()
            if session.editing {
                Button("Cancel", role: .cancel) { session.cancel() }
                    .disabled(session.working)
                Button("Save") { Task { await session.save() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(session.working || session.conflict)
            } else {
                Button("Edit") { session.beginEdit() }
                    .disabled(session.document == nil || session.working || session.conflict)
                Button("Done", action: onDone)
                    .keyboardShortcut(.cancelAction)
            }
        }
    }

    private var about: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text("About this file", style: .rowTitle, color: .textPrimary)
            MaxTheme.text(session.file.about, style: .body, color: .textSecondary).italic()
            if let document = session.document {
                MaxTheme.text(
                    memorySizeLine(
                        bytes: document.bytes, budgetBytes: document.budgetBytes,
                        locale: .current
                    ),
                    style: .caption, color: .textSecondary
                )
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func notice(_ message: String) -> some View {
        HStack {
            MaxTheme.text(message, style: .body, color: .destructive)
                .frame(maxWidth: .infinity, alignment: .leading)
            if session.conflict || session.document == nil {
                Button(session.conflict && session.editing ? "Discard draft and reload" : "Reload") {
                    Task { await session.load() }
                }
                .disabled(session.working)
            }
        }
    }
}

/// Renders the headings, lists and inline Markdown used by Max's documents.
private struct MemoryMarkdown: View {
    let content: String

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 6) {
                if content.isEmpty {
                    MaxTheme.text("This file is empty.", style: .body, color: .textSecondary)
                } else {
                    let lines = content.components(separatedBy: .newlines)
                    ForEach(lines.indices, id: \.self) { index in
                        line(lines[index])
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
        }
        .environment(\.openURL, OpenURLAction { url in
            switch url.scheme?.lowercased() {
            case "https", "http": .systemAction
            default: .discarded
            }
        })
    }

    private func line(_ value: String) -> Text {
        let level = value.prefix(while: { $0 == "#" }).count
        if (1...6).contains(level), value.dropFirst(level).first == " " {
            return Text(MarkdownInline.attributed(String(value.dropFirst(level + 1))))
                .font(level == 1 ? MaxTheme.TextStyle.profileName.font : MaxTheme.TextStyle.rowTitle.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
        }
        if value.hasPrefix("- ") || value.hasPrefix("* ") {
            var text = AttributedString("• ")
            text.append(MarkdownInline.attributed(String(value.dropFirst(2))))
            return styled(Text(text))
        }
        return styled(Text(MarkdownInline.attributed(value.isEmpty ? " " : value)))
    }

    private func styled(_ text: Text) -> Text {
        text.font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
    }
}
