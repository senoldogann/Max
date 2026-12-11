import Foundation
import SwiftUI

/// The Soul and Memory document viewer: the file's localized title, its
/// "About this file" note, and the rendered Markdown. Editing opens a
/// separate calm editor sheet, so the viewer never flips into raw text.
///
/// Shared by the Mac inspector sheet and the iOS profile segment. Each
/// target adds only its own chrome around it (the Mac's sheet size);
/// `onDone` closes the sheet. All state lives in the session, which
/// loads when the viewer appears.
public struct MemoryDocumentEditor: View {
    @Bindable private var session: MemoryDocumentSession
    private let onDone: () -> Void
    @State private var showingEditor = false

    public init(session: MemoryDocumentSession, onDone: @escaping () -> Void) {
        self.session = session
        self.onDone = onDone
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            header
            about
            if let issue = session.issue {
                MemoryDocumentNotice(session: session, message: issue)
            }
            if let document = session.document {
                MemoryMarkdown(content: document.content)
            } else if session.working {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Spacer()
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .task { await session.load() }
        .sheet(isPresented: $showingEditor) {
            MemoryDocumentEditSheet(session: session) { showingEditor = false }
                .background(MaxTheme.ColorToken.background.color)
                .interactiveDismissDisabled(session.editing || session.working)
        }
    }

    private var header: some View {
        HStack {
            MaxTheme.verbatim(session.file.title, style: .profileName, color: .textPrimary)
            Spacer()
            memoryCapsuleButton(title: Text("Edit", bundle: .module)) {
                session.beginEdit()
                showingEditor = true
            }
            .disabled(session.document == nil || session.working || session.conflict)
            memoryCapsuleButton(title: Text("Done", bundle: .module), action: onDone)
                .keyboardShortcut(.cancelAction)
        }
    }

    private var about: some View {
        VStack(alignment: .leading, spacing: 4) {
            MaxTheme.text(localized("About this file"), style: .rowTitle, color: .textPrimary)
            MaxTheme.verbatim(session.file.about, style: .body, color: .textSecondary).italic()
        }
        .accessibilityElement(children: .combine)
    }
}

/// The calm editor page: the document's text in a plain editor, with
/// Cancel and Save capsules. It closes when the session leaves editing:
/// a save, a cancel, or a reload after a conflict.
private struct MemoryDocumentEditSheet: View {
    @Bindable private var session: MemoryDocumentSession
    private let onDone: () -> Void

    init(session: MemoryDocumentSession, onDone: @escaping () -> Void) {
        self.session = session
        self.onDone = onDone
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                MaxTheme.verbatim(session.file.title, style: .profileName, color: .textPrimary)
                Spacer()
                memoryCapsuleButton(title: Text("Cancel", bundle: .module), role: .cancel) {
                    session.cancel()
                }
                .disabled(session.working)
                memoryCapsuleButton(title: Text("Save", bundle: .module)) {
                    Task { await session.save() }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(session.working || session.conflict)
            }
            if let issue = session.issue {
                MemoryDocumentNotice(session: session, message: issue)
            }
            TextEditor(text: $session.draft)
                .font(MaxTheme.TextStyle.code.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityLabel(session.file.title)
                .disabled(session.working)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .onChange(of: session.editing) { _, editing in
            if !editing { onDone() }
        }
    }
}

/// A load or save failure, with a reload when the draft is held by a
/// conflict or nothing loaded yet.
private struct MemoryDocumentNotice: View {
    @Bindable var session: MemoryDocumentSession
    let message: String

    var body: some View {
        HStack {
            MaxTheme.verbatim(message, style: .body, color: .destructive)
                .frame(maxWidth: .infinity, alignment: .leading)
            if session.conflict || session.document == nil {
                Button {
                    Task { await session.load() }
                } label: {
                    Text(
                        session.conflict && session.editing
                            ? localized("Discard draft and reload") : localized("Reload")
                    )
                }
                .disabled(session.working)
            }
        }
    }
}

/// A theme capsule button: a `surfaceMuted` capsule with `textPrimary`
/// ink, never the system blue text button.
private func memoryCapsuleButton(
    title: Text, role: ButtonRole? = nil, action: @escaping () -> Void
) -> some View {
    Button(role: role, action: action) {
        title
            .font(MaxTheme.TextStyle.body.font)
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
            .contentShape(Capsule())
    }
    .buttonStyle(.plain)
}

/// Renders the headings, lists and inline Markdown used by Max's documents,
/// with the same block renderer as the chat bubbles.
private struct MemoryMarkdown: View {
    let content: String

    var body: some View {
        ScrollView {
            Group {
                if content.isEmpty {
                    MaxTheme.text(localized("This file is empty."), style: .body, color: .textSecondary)
                } else {
                    MarkdownBlocksView(
                        content: content,
                        headings: true,
                        foreground: MaxTheme.ColorToken.textPrimary.color
                    )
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
}
