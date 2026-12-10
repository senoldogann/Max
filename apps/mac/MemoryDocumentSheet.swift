import Foundation
import MaxKit
import SwiftUI

struct MemoryDocumentSheet: View {
    let file: MemoryDocumentFile
    let client: MaxClient

    @Environment(\.dismiss) private var dismiss
    @State private var document: MemoryDocument?
    @State private var draft = ""
    @State private var editing = false
    @State private var working = false
    @State private var conflict = false
    @State private var issue: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            header
            about
            if let issue {
                notice(issue)
            }
            if editing {
                TextEditor(text: $draft)
                    .font(MaxTheme.TextStyle.code.font)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityLabel("Markdown text")
                    .disabled(working)
            } else if let document {
                MemoryMarkdown(content: document.content)
            } else if working {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Spacer()
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(minWidth: 480, idealWidth: 620, minHeight: 420, idealHeight: 520)
        .interactiveDismissDisabled(editing || working)
        .task { await load() }
    }

    private var header: some View {
        HStack {
            MaxTheme.text(file.name, style: .profileName, color: .textPrimary)
            Spacer()
            if editing {
                Button("Cancel", role: .cancel, action: cancel)
                    .disabled(working)
                Button("Save") { Task { await save() } }
                    .keyboardShortcut(.defaultAction)
                    .disabled(working || conflict)
            } else {
                Button("Edit") { beginEdit() }
                    .disabled(document == nil || working || conflict)
                Button("Done") { dismiss() }
                    .keyboardShortcut(.cancelAction)
            }
        }
    }

    private var about: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text("About this file", style: .rowTitle, color: .textPrimary)
            MaxTheme.text(file.about, style: .body, color: .textSecondary).italic()
            if let document {
                MaxTheme.text(
                    memorySizeLine(
                        bytes: document.bytes, budgetBytes: document.budgetBytes, locale: .current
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
            if conflict || document == nil {
                Button(conflict && editing ? "Discard draft and reload" : "Reload") {
                    Task { await load() }
                }
                .disabled(working)
            }
        }
    }

    private func beginEdit() {
        guard let document else { return }
        draft = document.content
        issue = nil
        editing = true
    }

    private func cancel() {
        editing = false
        draft = ""
        if !conflict {
            issue = nil
        }
    }

    private func load() async {
        guard !working else { return }
        working = true
        defer { working = false }
        do {
            let loaded = try await client.readMemory(file: file)
            guard !Task.isCancelled else { return }
            document = loaded
            draft = ""
            editing = false
            conflict = false
            issue = nil
        } catch {
            if !Task.isCancelled {
                issue = conflict && editing ? "Couldn’t load the new version. Your draft is still here."
                    : "Couldn’t open this file."
            }
        }
    }

    private func save() async {
        guard !working, !conflict, let document else { return }
        working = true
        defer { working = false }
        do {
            self.document = try await client.writeMemory(
                file: file, content: draft, baseSHA256: document.sha256
            )
            draft = ""
            editing = false
            issue = nil
        } catch MaxClientError.http(let status, _) {
            switch status {
            case 409:
                conflict = true
                issue = "Max changed this file while you were editing."
            case 413:
                issue = "This file is over 64 KB. Shorten it before saving."
            case 422 where file == .soul:
                issue = "SOUL.md can’t be empty."
            default:
                issue = "Couldn’t save. Your draft is still here."
            }
        } catch {
            issue = "Couldn’t save. Your draft is still here."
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
        text.font(MaxTheme.TextStyle.body.font).foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
    }
}
