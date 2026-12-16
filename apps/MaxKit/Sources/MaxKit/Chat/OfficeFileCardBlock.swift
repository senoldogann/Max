import SwiftUI
#if os(macOS)
    import AppKit
#endif

/// An office file under a reply as one compact row (task 915): bare
/// kind glyph, name, quiet meta line (state, kind, size), compactCard
/// radius; no pill, big buttons or path on the row (summary and path
/// live in the menu head and tooltip). On the Mac the row opens the
/// file and the menu (… or right-click) keeps Open, Show in Finder and
/// Copy path; on the iPhone the row copies the verified path with a
/// quiet confirmation, long-press for its menu. Actions use only the
/// verified `openPath`; a legacy card without one is dimmed and inert.
public struct OfficeFileCardBlock: View {
    private let card: OfficeFileCard
    @State private var openFailed = false  // a failed Open, inline, never silent (889)
    @State private var copiedAt: Date?  // last copy, for the quiet confirmation
    @State private var hovered = false

    public init(_ card: OfficeFileCard) {
        self.card = card
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            row
            #if os(macOS)
                if openFailed {
                    MaxInlineError(
                        message: String(
                            localized: "Could not open the file. Try again.",
                            table: "Chat", bundle: .module
                        ),
                        action: MaxStateAction(
                            title: localized("Try again", table: "Shared"), isRunning: false
                        ) {
                            openFile()
                        }
                    )
                    .accessibilityIdentifier("office-file-card-open-error")
                }
            #else
                if copiedAt != nil {
                    MaxTheme.text(
                        localized("Path copied — the file is on your Mac.", table: "Chat"),
                        style: .caption)
                    .padding(.horizontal, 4)
                    .accessibilityHidden(true)
                }
            #endif
        }
        .frame(maxWidth: maxWidth, alignment: .leading)
        .task(id: copiedAt) {
            guard copiedAt != nil else { return }
            try? await Task.sleep(for: .seconds(3))
            if !Task.isCancelled { copiedAt = nil }
        }
    }

    // No context menu on a legacy card: it would open empty.
    @ViewBuilder
    private var row: some View {
        if card.verifiedPath != nil {
            rowContent.contextMenu { menuItems }
        } else {
            rowContent
        }
    }

    private var rowContent: some View {
        HStack(spacing: 2) {
            primaryButton
            #if os(macOS)
                if card.verifiedPath != nil {
                    menuButton
                }
            #endif
        }
        .padding(.leading, 12).padding(.trailing, 8)
        .background(
            (hovered && isActionable
                ? MaxTheme.ColorToken.surfaceMuted : MaxTheme.ColorToken.surface).color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.compactCard, style: .continuous)
        )
        .overlay {
            RoundedRectangle(cornerRadius: MaxTheme.Radius.compactCard, style: .continuous)
                .stroke(MaxTheme.ColorToken.controlStroke.color, lineWidth: 1)
                .allowsHitTesting(false)
        }
        .opacity(card.verifiedPath == nil ? 0.55 : 1)
        #if os(macOS)
            .onHover { hovered = $0 }
        #endif
        .help(Text(verbatim: tooltip))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("office-file-card")
    }

    // Task 925: the label itself carries the row height (56 pt on
    // iPhone, 50 pt on Mac) and its content shape, so the primary
    // tap target is the full row, not just the two text lines.
    // Internal so the frame-height test can measure the button.
    var primaryButton: some View {
        Button { primaryAction() } label: {
            HStack(spacing: 10) {
                kindIcon.view(size: glyphSize)
                    .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    nameLine
                    MaxTheme.verbatim(metaLine, style: .caption).lineLimit(1)
                        .truncationMode(.tail)
                }
                Spacer(minLength: 0)
                #if !os(macOS)
                    if card.verifiedPath != nil {
                        (copiedAt == nil ? MaxIcon.copy : MaxIcon.check)
                            .view(size: 18)
                            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                            .accessibilityHidden(true)
                    }
                #endif
            }
            .frame(maxWidth: .infinity, minHeight: rowHeight, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .disabled(!isActionable)
        .accessibilityLabel(Text(verbatim: spokenLabel))
        .accessibilityHint(Text(verbatim: spokenHint))
        .accessibilityActions { customActions }
        .accessibilityIdentifier("office-file-card-open")
    }

    private var nameLine: some View {
        let parts = officeFileNameParts(card.name)
        return HStack(spacing: 0) {
            MaxTheme.verbatim(parts.stem, style: .namePill).lineLimit(1)
                .truncationMode(.tail)
            MaxTheme.verbatim(parts.extension, style: .namePill).lineLimit(1).fixedSize()
        }
    }

    #if os(macOS)
        private var menuButton: some View {
            Menu { menuItems } label: {
                MaxIcon.more.view(size: 18)
                    .frame(width: 36, height: 36)
                    .contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.maxPlain).menuIndicator(.hidden)
            .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            .accessibilityLabel(Text(localized("More", table: "Shared")))
            .accessibilityIdentifier("office-file-card-menu")
        }
    #endif

    // Shared menu: summary/path head, then this platform's actions.
    // Finder has no glyph: no folder asset, only two kind glyphs added.
    @ViewBuilder
    private var menuItems: some View {
        if card.verifiedPath != nil {
            Section {
                #if os(macOS)
                    Button {
                        openFile()
                    } label: {
                        Label { Text(localized("Open", table: "Chat")) }
                            icon: { MaxIcon.externalLink.image }
                    }
                    .disabled(card.fileURL == nil)
                    Button {
                        showInFinder()
                    } label: {
                        Text(localized("Show in Finder", table: "Shared"))
                    }
                    .disabled(card.fileURL == nil)
                    .accessibilityIdentifier("office-file-card-finder")
                #endif
                Button {
                    copyPath()
                } label: {
                    Label { Text(localized("Copy path", table: "Chat")) }
                        icon: { MaxIcon.copy.image }
                }
                .accessibilityIdentifier("office-file-card-copy-path")
            } header: {
                Text(verbatim: tooltip)
            }
        }
    }

    @ViewBuilder
    private var customActions: some View {
        #if os(macOS)
            if card.fileURL != nil {
                Button(String(localized: "Show in Finder", table: "Shared", bundle: .module)) {
                    showInFinder()
                }
            }
        #endif
        if card.verifiedPath != nil {
            Button(String(localized: "Copy path", table: "Chat", bundle: .module)) {
                copyPath()
            }
        }
    }

    private func primaryAction() {
        #if os(macOS)
            openFile()
        #else
            copyPath()
        #endif
    }

    #if os(macOS)
        private func openFile() {
            guard let url = card.fileURL else { return }
            openFailed = !NSWorkspace.shared.open(url)
        }
        private func showInFinder() {
            if let url = card.fileURL {
                NSWorkspace.shared.activateFileViewerSelecting([url])
            }
        }
    #endif

    private func copyPath() {
        guard let verifiedPath = card.verifiedPath else { return }
        copyToClipboard(verifiedPath)
        copiedAt = Date()
        AccessibilityNotification.Announcement(String(
            localized: "Path copied — the file is on your Mac.", table: "Chat", bundle: .module
        )).post()
    }
    private var isActionable: Bool {
        #if os(macOS)
            card.fileURL != nil
        #else
            card.verifiedPath != nil
        #endif
    }
    private var kindIcon: MaxIcon {
        switch card.format {
        case .docx: .fileText
        case .xlsx: .fileSpreadsheet
        case .pptx: .presentation
        }
    }
    private var kindName: String {
        switch card.format {
        case .docx: "Word"
        case .xlsx: "Excel"
        case .pptx: "PowerPoint"
        }
    }
    private var actionText: String {
        switch card.action {
        case .created: String(localized: "Created", table: "Chat", bundle: .module)
        case .edited: String(localized: "Edited", table: "Chat", bundle: .module)
        case .appended: String(localized: "Appended", table: "Chat", bundle: .module)
        }
    }
    private var sizeText: String? {
        card.sizeBytes.map {
            ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file)
        }
    }
    private var metaLine: String {
        [actionText, kindName, sizeText].compactMap { $0 }.joined(separator: " · ")
    }
    private var spokenLabel: String {
        [card.name, actionText, kindName, sizeText].compactMap { $0 }.joined(separator: ", ")
    }
    private var spokenHint: String {
        #if os(macOS)
            String(localized: "Opens the file", table: "Chat", bundle: .module)
        #else
            String(localized: "Copies the file's path", table: "Chat", bundle: .module)
        #endif
    }
    private var tooltip: String {
        [card.summary, card.path].filter { !$0.isEmpty }.joined(separator: "\n")
    }
    #if os(macOS)
        private let glyphSize: CGFloat = 20
        private let rowHeight: CGFloat = 50
        private let maxWidth: CGFloat = 420
    #else
        private let glyphSize: CGFloat = 22
        private let rowHeight: CGFloat = 56
        private let maxWidth: CGFloat = .infinity
    #endif
}


/// "Report.docx" split as ("Report", ".docx") so the row truncates the
/// stem and keeps the extension; no extension keeps the name whole.
func officeFileNameParts(_ name: String) -> (stem: String, extension: String) {
    guard let dot = name.lastIndex(of: "."), dot != name.startIndex else {
        return (name, "")
    }
    return (String(name[..<dot]), String(name[dot...]))
}
