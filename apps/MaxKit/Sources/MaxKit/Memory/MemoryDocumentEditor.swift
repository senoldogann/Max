import Foundation
import SwiftUI

/// The Identity, Soul and Memory document viewer, per `docs/design/documents.md`
/// "Document viewer": a collapse control on the left, the file's title centered,
/// an Edit capsule and a more menu on the right, the italic "About this file"
/// note (above the content, never part of the file), and the
/// rendered Markdown. Editing opens `MemoryDocumentEditPage` in its own
/// sheet, so the viewer never flips into raw text.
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
            MemoryDocumentEditPage(session: session) { showingEditor = false }
                .background(MaxTheme.ColorToken.background.color)
                .interactiveDismissDisabled(session.editing || session.working)
        }
    }

    private var header: some View {
        ZStack {
            MaxTheme.verbatim(session.file.title, style: .sheetTitle)
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
            HStack {
                MemoryCloseButton(action: onDone)
                Spacer()
                MemoryCapsuleButton(title: localized("Edit", table: "Shared"), icon: .pencil, fill: .surfaceMuted, ink: .textPrimary) {
                    session.beginEdit()
                    showingEditor = true
                }
                .disabled(session.document == nil || session.working || (session.conflict && !session.editing))
                moreMenu
            }
        }
    }

    /// The more menu: the same Edit as the capsule, and a reload for a
    /// file Max changed while the viewer was open.
    private var moreMenu: some View {
        Menu {
            Button {
                session.beginEdit()
                showingEditor = true
            } label: {
                Label {
                    Text(localized("Edit", table: "Shared"))
                } icon: {
                    MaxIcon.pencil.image
                }
            }
            .disabled(session.document == nil || session.working || session.conflict)
            Button {
                Task { await session.load() }
            } label: {
                Label {
                    Text(localized("Reload", table: "Memory"))
                } icon: {
                    MaxIcon.refresh.image
                }
            }
            .disabled(session.working)
        } label: {
            MaxIcon.moreVertical.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
                .background(MaxTheme.ColorToken.surface.color, in: Circle())
                .overlay { Circle().strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1) }
                .contentShape(Circle())
        }
        .accessibilityLabel(Text(localized("More", table: "Shared")))
    }

    /// "About this file", then what the file holds, both quiet and italic
    /// so the note never outweighs the document under it.
    private var about: some View {
        VStack(alignment: .leading, spacing: 2) {
            MaxTheme.text(localized("About this file", table: "Memory"), style: .rowSubtitle).bold().italic()
            MaxTheme.verbatim(session.file.about, style: .rowSubtitle).italic()
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}

/// The calm editor page: the document's text in a `surface` card, with
/// Cancel and Save capsules over it, Save the filled one. It closes when
/// the session leaves editing: a save, a cancel, or a reload after a
/// conflict. The iOS profile opens it straight from its Edit capsule; the
/// viewer opens it from its own.
public struct MemoryDocumentEditPage: View {
    @Bindable private var session: MemoryDocumentSession
    private let onDone: () -> Void

    public init(session: MemoryDocumentSession, onDone: @escaping () -> Void) {
        self.session = session
        self.onDone = onDone
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            ZStack {
                MaxTheme.verbatim(session.file.title, style: .sheetTitle)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                HStack {
                    MemoryCapsuleButton(title: localized("Cancel", table: "Shared"), icon: nil, fill: .surfaceMuted, ink: .textPrimary) {
                        session.cancel()
                    }
                    .keyboardShortcut(.cancelAction)
                    .disabled(session.working)
                    Spacer()
                    MemoryCapsuleButton(title: localized("Save", table: "Shared"), icon: nil, fill: .userBubble, ink: .background) {
                        Task { await session.save() }
                    }
                    .keyboardShortcut(.defaultAction)
                    .disabled(session.working || session.conflict)
                }
            }
            if let issue = session.issue {
                MemoryDocumentNotice(session: session, message: issue)
            }
            TextEditor(text: $session.draft)
                .font(MaxTheme.TextStyle.code.font)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .scrollContentBackground(.hidden)
                .accessibilityLabel(session.file.title)
                .disabled(session.working)
                .padding(12)
                .background(
                    MaxTheme.ColorToken.surface.color,
                    in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
                )
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .onChange(of: session.editing) { _, editing in
            if !editing { onDone() }
        }
    }
}

/// A load or save failure. When reloading helps (a conflict, or nothing
/// loaded yet) it is the shared inline error with the reload as its
/// action; otherwise the glyph and the sentence alone. Never red text.
private struct MemoryDocumentNotice: View {
    @Bindable var session: MemoryDocumentSession
    let message: String

    var body: some View {
        if session.conflict || session.document == nil {
            MaxInlineError(message: message, action: reload)
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                MaxIcon.alert.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: 14, height: 14)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(message, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .accessibilityElement(children: .combine)
        }
    }

    private var reload: MaxStateAction {
        MaxStateAction(
            title: session.conflict && session.editing
                ? localized("Discard draft and reload", table: "Memory") : localized("Reload", table: "Memory"),
            isRunning: session.working
        ) {
            Task { await session.load(discardingDraft: true) }
        }
    }
}

/// The viewer's way out: on iOS the 44 pt collapse circle of the sheets, on
/// the Mac a "Done" capsule that Escape also presses.
private struct MemoryCloseButton: View {
    let action: () -> Void

    var body: some View {
        #if os(iOS)
            Button(action: action) {
                MaxIcon.collapse.image
                    .renderingMode(.template)
                    .resizable()
                    .scaledToFit()
                    .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .frame(width: MaxTheme.Spacing.chromeButtonSize, height: MaxTheme.Spacing.chromeButtonSize)
                    .maxGlassSurface(Circle())
                    .contentShape(Circle())
            }
            .buttonStyle(MaxPressedOpacityStyle())
            .keyboardShortcut(.cancelAction)
            .accessibilityLabel(Text(localized("Close", table: "Shared")))
        #else
            MemoryCapsuleButton(title: localized("Done", table: "Shared"), icon: nil, fill: .surfaceMuted, ink: .textPrimary, action: action)
                .keyboardShortcut(.cancelAction)
        #endif
    }
}

/// A glass capsule button, never the system blue text button: a leading
/// glyph when there is one, the label in `namePill`, 44 pt tall on iOS and
/// the Mac's regular control height there. Save is the one primary
/// action: prominent glass tinted with its fill.
private struct MemoryCapsuleButton: View {
    let title: LocalizedStringResource
    let icon: MaxIcon?
    let fill: MaxTheme.ColorToken
    let ink: MaxTheme.ColorToken
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let icon {
                    icon.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                        .foregroundStyle(ink.color)
                        .accessibilityHidden(true)
                }
                MaxTheme.text(title, style: .namePill, color: ink)
            }
            .padding(.horizontal, 16)
            .frame(minHeight: MemoryCapsuleButton.height)
            .modifier(MemoryCapsuleGlass(fill: fill))
            .contentShape(Capsule())
        }
        .buttonStyle(MaxPressedOpacityStyle())
    }

    #if os(iOS)
        private static let height: CGFloat = MaxTheme.Spacing.minTouchTarget
    #else
        private static let height: CGFloat = 30
    #endif
}

/// The capsule's glass: the filled Save capsule is the primary action,
/// prominent glass tinted with `userBubble`; Edit, Cancel and Done are
/// plain glass over the sheet.
private struct MemoryCapsuleGlass: ViewModifier {
    let fill: MaxTheme.ColorToken

    func body(content: Content) -> some View {
        if fill == .userBubble {
            content.maxProminentGlassSurface(Capsule(), tint: fill.color)
        } else {
            content.maxGlassSurface(Capsule(), fill: fill)
        }
    }
}

/// Renders the headings, lists and inline Markdown used by Max's documents,
/// with the same block renderer as the chat bubbles.
private struct MemoryMarkdown: View {
    let content: String

    var body: some View {
        ScrollView {
            Group {
                if content.isEmpty {
                    MaxTheme.text(localized("This file is empty.", table: "Memory"), style: .body, color: .textSecondary)
                } else {
                    MarkdownBlocksView(
                        content: content,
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
