import MaxKit
import SwiftUI

/// The command palette `⌘K` and the rail's search icon open
/// (`docs/mac-design.md`, "Search"): a floating card centered over the
/// window, a search field, then the recents, or the chats the engine's
/// `query` matched, ranked by `commandPaletteRows`. `↑` and `↓` move the
/// selection, `Return` opens it, `Esc` or a click on the scrim closes.
/// It is the chat list's one route (task 856): a row's context menu and
/// VoiceOver actions rename, pin and delete the chat, as the removed
/// chat list panel's rows did, and a "Show all chats" row under a capped
/// list lifts the cap in place. It searches chats only until the local
/// matches exist, and the footer says so instead of showing dead rows.
/// Its list is its own `SideChatList`, made by the root each time it
/// opens, so a palette query never narrows the root list or Spotlight.
/// The list is nil while maxd is not running; the palette still opens
/// and says why it is empty.
struct MacCommandPalette: View {
    let list: SideChatList?
    let onOpen: (String) -> Void
    let onRename: (String, String) -> Void
    let onDelete: (String) -> Void
    let onPin: (DrawerSideChat) -> Void
    let onClose: () -> Void

    @State private var query = ""
    @State private var selection = 0
    /// "Show all chats" lifted the cap for this query; typing re-caps.
    @State private var showsAll = false
    @State private var renamingID: String?
    @State private var renameDraft = ""
    @State private var deletingChat: DrawerSideChat?
    @FocusState private var searchFocused: Bool
    @FocusState private var renameFocused: Bool
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar

    private var rows: [DrawerSideChat] {
        guard let list else { return [] }
        return commandPaletteRows(
            chats: list.rows, query: query, locale: locale, limit: showsAll ? .max : nil
        )
    }

    /// The cap hides chats the engine answered with.
    private var hasMore: Bool {
        !showsAll && (list?.rows.count ?? 0) > rows.count
    }

    /// Rows plus the overflow row, so arrows and `Return` reach it.
    private var selectableCount: Int { rows.count + (hasMore ? 1 : 0) }

    private var isSearching: Bool { sideChatSearchQuery(query) != nil }

    var body: some View {
        VStack(spacing: 0) {
            searchField
            Divider()
            if let renamingID {
                renameEditor(id: renamingID)
                Divider()
            }
            content
            Divider()
            footer
        }
        .frame(width: 560, height: 480)
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.panel)
        )
        .overlay {
            RoundedRectangle(cornerRadius: MaxTheme.Radius.panel)
                .strokeBorder(MaxTheme.ColorToken.separator.color, lineWidth: 1)
        }
        .shadow(
            color: .black.opacity(MaxTheme.Shadow.modalOpacity),
            radius: MaxTheme.Shadow.modalRadius, y: MaxTheme.Shadow.modalY
        )
        .deleteChatConfirmation(chat: $deletingChat, onDelete: onDelete)
        .onAppear {
            searchFocused = true
            // The recents, fresh: the list was made for this opening.
            Task { await list?.load(openConversationID: nil, query: "") }
        }
        .onChange(of: query) { _, newValue in
            selection = 0
            showsAll = false
            list?.setQuery(newValue)
        }
        .onChange(of: rows.map(\.id)) { _, _ in
            selection = commandPaletteMovedSelection(selection, by: 0, rowCount: selectableCount)
        }
        .onExitCommand(perform: onClose)
    }

    /// The query field, focused as the palette opens; `Return` opens
    /// the selected row and the arrows move it without leaving it.
    private var searchField: some View {
        HStack(spacing: 10) {
            MaxIcon.search.view(size: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            TextField("Search chats", text: $query)
                .textFieldStyle(.plain)
                .font(MaxTheme.TextStyle.macChatBody.font)
                .autocorrectionDisabled()
                .focused($searchFocused)
                .onSubmit(openSelected)
                .onKeyPress(.downArrow) { moveSelection(by: 1) }
                .onKeyPress(.upArrow) { moveSelection(by: -1) }
                .accessibilityLabel("Search chats")
                .accessibilityIdentifier("command-palette-search")
            if !query.isEmpty {
                Button {
                    query = ""
                } label: {
                    MaxIcon.close.view(size: 12)
                }
                .buttonStyle(MaxIconButtonStyle.quiet)
                .help("Clear search")
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 16)
        .frame(height: 56)
    }

    @ViewBuilder
    private var content: some View {
        if rows.isEmpty {
            emptyState
        } else {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 2) {
                        if let failure = list?.failure {
                            failureLine(failure)
                        }
                        if !isSearching {
                            MaxTheme.text("Recents", style: .sectionHeader)
                                .padding(.horizontal, 12)
                                .padding(.top, 10)
                                .padding(.bottom, 4)
                        }
                        ForEach(Array(rows.enumerated()), id: \.element.id) { index, chat in
                            row(chat, index: index)
                        }
                        if hasMore {
                            showAllRow
                        }
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 8)
                }
                .onChange(of: selection) { _, newValue in
                    if rows.indices.contains(newValue) {
                        proxy.scrollTo(rows[newValue].id)
                    } else if hasMore, newValue == rows.count {
                        proxy.scrollTo(Self.showAllRowID)
                    }
                }
                // Lifting the cap can leave the selection's value
                // unchanged (it already named the first revealed row),
                // so the change above never fires; scroll explicitly.
                .onChange(of: showsAll) { _, lifted in
                    if lifted, rows.indices.contains(selection) {
                        proxy.scrollTo(rows[selection].id)
                    }
                }
            }
        }
    }

    private static let showAllRowID = "command-palette-show-all"

    /// The overflow row: activating it lifts the cap in place.
    private var showAllRow: some View {
        let isSelected = selection == rows.count
        return Button {
            showAllChats()
        } label: {
            HStack(spacing: 10) {
                MaxIcon.list.view(size: 18)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.text("Show all chats", style: .rowTitle)
                    .lineLimit(1)
                Spacer(minLength: 8)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .frame(height: 44)
            .macRowSelection(isSelected)
            .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .onHover { hovering in
            if hovering { selection = rows.count }
        }
        .accessibilityLabel(Text("Show all chats"))
        .accessibilityIdentifier(Self.showAllRowID)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .id(Self.showAllRowID)
    }

    /// Why there is nothing to open: maxd away, no chats yet, or no match.
    private var emptyState: some View {
        VStack(spacing: 8) {
            if let failure = list?.failure {
                failureLine(failure)
            }
            MaxTheme.text(emptyText, style: .caption)
                .accessibilityIdentifier("command-palette-empty")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(16)
    }

    private var emptyText: LocalizedStringResource {
        if list == nil { return "Max is not running" }
        return isSearching ? "No chats match your search." : "Chats you start show up here."
    }

    /// A failed load, rename, pin or delete, in words.
    private func failureLine(_ failure: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            MaxIcon.alert.view(size: 12)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(failure, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 12)
        .accessibilityElement(children: .combine)
    }

    /// One chat: icon, title and snippet on one line, time trailing.
    /// The keyboard selection carries the quiet fill; hovering moves
    /// it, a click opens the chat, and the context menu and VoiceOver
    /// actions rename, pin and delete it (task 856).
    private func row(_ chat: DrawerSideChat, index: Int) -> some View {
        let time = chat.activityAt.map {
            relativeTimeText($0, now: .now, calendar: calendar, locale: locale)
        }
        let isSelected = index == selection
        return Button {
            onOpen(chat.id)
        } label: {
            HStack(spacing: 10) {
                MaxIcon.chat.view(size: 18)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(chat.title, style: .rowTitle)
                    .lineLimit(1)
                    .layoutPriority(1)
                if let preview = chat.preview {
                    MaxTheme.verbatim(preview, style: .rowSubtitle)
                        .lineLimit(1)
                }
                Spacer(minLength: 8)
                ScheduleChatIcon(isScheduled: chat.isScheduleHome)
                if chat.pinned == true { MaxIcon.pin.view(size: 12).accessibilityHidden(true) }
                if let time {
                    MaxTheme.verbatim(time, style: .caption, color: .textSecondary)
                        .lineLimit(1)
                        .fixedSize(horizontal: true, vertical: false)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .frame(height: 44)
            .macRowSelection(isSelected)
            .contentShape(Rectangle())
        }
        .buttonStyle(.maxPlain)
        .onHover { hovering in
            if hovering { selection = index }
        }
        .contextMenu {
            if list?.canPin == true {
                Button(pinToggleTitle(chat)) { onPin(chat) }
                    .accessibilityIdentifier("command-palette-pin-\(chat.id)")
            }
            Button("Rename…") { beginRename(chat) }
                .accessibilityIdentifier("command-palette-rename-\(chat.id)")
            Button("Delete chat…", role: .destructive) { deletingChat = chat }
                .accessibilityIdentifier("command-palette-delete-\(chat.id)")
        }
        .accessibilityLabel(accessibilityLabel(chat, time: time))
        .accessibilityIdentifier("command-palette-row-\(chat.id)")
        .accessibilityHint("Opens the chat")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityActions {
            if list?.canPin == true {
                Button(pinToggleTitle(chat)) { onPin(chat) }
            }
        }
        .accessibilityAction(named: "Rename") {
            beginRename(chat)
        }
        .accessibilityAction(named: "Delete chat") {
            deletingChat = chat
        }
    }

    private var validTitle: String? {
        guard let title = sideChatSearchQuery(renameDraft), title.unicodeScalars.count <= 120
        else { return nil }
        return title
    }

    /// The panel's inline rename editor, same 1–120 rule; saving or
    /// cancelling hands focus back to the search field.
    private func renameEditor(id: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                TextField("Title", text: $renameDraft)
                    .textFieldStyle(.plain)
                    .padding(.horizontal, 10)
                    .frame(height: 28)
                    .background(
                        MaxTheme.ColorToken.surfaceMuted.color,
                        in: RoundedRectangle(cornerRadius: 8, style: .continuous)
                    )
                    .accessibilityLabel("Chat title")
                    .accessibilityIdentifier("command-palette-rename-title")
                    .focused($renameFocused)
                    .onSubmit { saveRename(id: id) }
                    .onExitCommand { endRename() }
                Button("Cancel", role: .cancel) { endRename() }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .accessibilityIdentifier("command-palette-rename-cancel")
                Button("Save") { saveRename(id: id) }
                    .buttonStyle(MacPrimaryButtonStyle())
                    .disabled(validTitle == nil)
                    .accessibilityIdentifier("command-palette-rename-save")
            }
            MaxTheme.text("Use 1 to 120 characters.", style: .caption)
        }
        .padding(12)
        .onAppear { renameFocused = true }
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }

    private func saveRename(id: String) {
        guard let title = validTitle else { return }
        endRename()
        onRename(id, title)
    }

    private func endRename() {
        renamingID = nil
        searchFocused = true
    }

    /// What the palette searches, and its keys.
    private var footer: some View {
        HStack {
            MaxTheme.text(
                "Chats only for now · ↑↓ move · Return opens · Esc closes",
                style: .caption
            )
            .accessibilityIdentifier("command-palette-footer")
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .frame(height: 36)
    }

    private func moveSelection(by delta: Int) -> KeyPress.Result {
        selection = commandPaletteMovedSelection(selection, by: delta, rowCount: selectableCount)
        return .handled
    }

    /// Lifts the cap and lands the selection on the first row it
    /// reveals (the index the overflow row held), however the row was
    /// activated — arrows, click or VoiceOver.
    private func showAllChats() {
        selection = rows.count
        showsAll = true
    }

    private func openSelected() {
        if hasMore, selection == rows.count {
            showAllChats()
            return
        }
        guard rows.indices.contains(selection) else { return }
        onOpen(rows[selection].id)
    }

    /// The title, preview and time VoiceOver reads.
    private func accessibilityLabel(_ chat: DrawerSideChat, time: String?) -> String {
        let title = chat.isScheduleHome
            ? String(localized: "Scheduled work: \(chat.title)") : chat.title
        return [title, chat.preview, time].compactMap { $0 }.joined(separator: ". ")
    }
}

extension View {
    /// The quiet selection: a `surfaceMuted` fill, never the accent.
    func macRowSelection(_ isSelected: Bool) -> some View {
        background {
            if isSelected {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
            }
        }
    }
}
