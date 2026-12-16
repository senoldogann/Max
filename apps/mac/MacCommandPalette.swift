import MaxKit
import SwiftUI

/// The command palette `⌘K` and the rail's search icon open
/// (`docs/mac-design.md`, "Search"): a floating card centered over the
/// window, a search field, then the recents, or the chats the engine's
/// `query` matched, ranked by `commandPaletteRows`. `↑` and `↓` move the
/// selection, `Return` opens it, `Esc` or a click on the scrim closes.
///
/// It searches chats only until the local matches (goals, schedules,
/// settings, destinations) exist, and the footer says so instead of
/// showing dead rows. Its list is its own `SideChatList`, made by the
/// root each time it opens, so a palette query never narrows the chat
/// list panel's rows or the Spotlight index. The list is nil while maxd
/// is not running; the palette still opens and says why it is empty.
struct MacCommandPalette: View {
    let list: SideChatList?
    let onOpen: (String) -> Void
    let onClose: () -> Void

    @State private var query = ""
    @State private var selection = 0
    @FocusState private var searchFocused: Bool
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar

    private var rows: [DrawerSideChat] {
        guard let list else { return [] }
        return commandPaletteRows(chats: list.rows, query: query, locale: locale)
    }

    private var isSearching: Bool { sideChatSearchQuery(query) != nil }

    var body: some View {
        VStack(spacing: 0) {
            searchField
            Divider()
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
        .onAppear {
            searchFocused = true
            // The recents, fresh: the list was made for this opening.
            Task { await list?.load(openConversationID: nil, query: "") }
        }
        .onChange(of: query) { _, newValue in
            selection = 0
            list?.setQuery(newValue)
        }
        .onChange(of: rows.map(\.id)) { _, ids in
            selection = commandPaletteMovedSelection(selection, by: 0, rowCount: ids.count)
        }
        .onExitCommand(perform: onClose)
    }

    /// The query field, focused as the palette opens so typing filters at
    /// once. `Return` opens the selected row; the arrows move it without
    /// leaving the field.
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
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.maxPlain)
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
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 8)
                }
                .onChange(of: selection) { _, newValue in
                    guard rows.indices.contains(newValue) else { return }
                    proxy.scrollTo(rows[newValue].id)
                }
            }
        }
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

    /// A failed load, in words; the next keystroke retries the search.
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

    /// One chat: its icon, title and gray snippet on one line, the time at
    /// the trailing edge. The keyboard selection carries the quiet fill;
    /// hovering moves it, and a click opens the chat.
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
        .accessibilityLabel(accessibilityLabel(chat, time: time))
        .accessibilityIdentifier("command-palette-row-\(chat.id)")
        .accessibilityHint("Opens the chat")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    /// What the palette searches, and its keys, until the local matches
    /// join the chats.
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
        selection = commandPaletteMovedSelection(selection, by: delta, rowCount: rows.count)
        return .handled
    }

    private func openSelected() {
        guard rows.indices.contains(selection) else { return }
        onOpen(rows[selection].id)
    }

    /// The title, preview and time VoiceOver reads, as the chat list
    /// panel's rows read.
    private func accessibilityLabel(_ chat: DrawerSideChat, time: String?) -> String {
        let title = chat.isScheduleHome
            ? String(localized: "Scheduled work: \(chat.title)") : chat.title
        return [title, chat.preview, time].compactMap { $0 }.joined(separator: ". ")
    }
}
