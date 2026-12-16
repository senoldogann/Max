import MaxKit
import SwiftUI

/// The chat list panel the "Chats" pill opens (`docs/mac-design.md`):
/// search, then every chat newest first, with the open one marked, and
/// New chat pinned at the foot. The root owns the list and the actions;
/// this only draws what `SideChatList` holds and collects a rename or a
/// delete. It is a popover over the chat, never a column: the chat behind
/// it does not resize.
struct MacChatListPanel: View {
    let list: SideChatList
    @Binding var searchText: String
    /// The chat shown in the Chat destination right now, or nil when another
    /// destination is showing; its row carries the selection.
    let selectedChatID: String?
    let onOpen: (String) -> Void
    let onRename: (String, String) -> Void
    let onDelete: (String) -> Void
    let onNewChat: () -> Void
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar
    @FocusState private var renameFocused: Bool

    /// The chat being renamed and the title in the inline editor.
    @State private var renamingID: String?
    @State private var renameDraft = ""
    /// The chat the delete confirmation is asking about.
    @State private var deletingChat: DrawerSideChat?
    /// The measured rows and rename editor, so the panel fits its
    /// content between the height tokens instead of always standing
    /// at the maximum (task 669).
    @State private var rowsHeight: CGFloat = 0
    @State private var renameHeight: CGFloat = 0

    var body: some View {
        VStack(spacing: 0) {
            searchField
                .padding([.horizontal, .top], 12)
                .padding(.bottom, 8)
            if let renamingID {
                renameEditor(id: renamingID)
                    .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) {
                        renameHeight = $0
                    }
            }
            ScrollView {
                TimelineView(.periodic(from: .now, by: 60)) { context in
                    chatRows(now: context.date)
                        .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) {
                            rowsHeight = $0
                        }
                }
            }
            Divider()
            newChatRow
        }
        .frame(
            width: MaxTheme.Spacing.chatListPanelWidth,
            height: chatListPanelHeight(contentHeight: contentHeight)
        )
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.panel)
        )
        .deleteChatConfirmation(chat: $deletingChat, onDelete: onDelete)
    }

    /// Search field with its padding, the rename editor while it shows,
    /// the rows, and the pinned New chat row under its divider.
    private var contentHeight: CGFloat {
        48 + (renamingID == nil ? 0 : renameHeight) + rowsHeight + 41
    }

    private func chatRows(now: Date) -> some View {
        LazyVStack(spacing: 2) {
            if let failure = list.failure {
                failureLine(failure)
            }
            if list.rows.isEmpty {
                emptyText
            } else {
                ForEach(list.rows) { chat in
                    row(chat, now: now)
                }
            }
        }
        .padding(.horizontal, 8)
        .padding(.bottom, 8)
    }

    private var validTitle: String? {
        guard let title = sideChatSearchQuery(renameDraft), title.unicodeScalars.count <= 120 else {
            return nil
        }
        return title
    }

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
                    .accessibilityIdentifier("chats-panel-rename-title")
                    .focused($renameFocused)
                    .onSubmit { saveRename(id: id) }
                    .onExitCommand { renamingID = nil }
                Button("Cancel", role: .cancel) { renamingID = nil }
                    .buttonStyle(MacSecondaryButtonStyle())
                    .accessibilityIdentifier("chats-panel-rename-cancel")
                Button("Save") { saveRename(id: id) }
                    .buttonStyle(MacPrimaryButtonStyle())
                    .disabled(validTitle == nil)
                    .accessibilityIdentifier("chats-panel-rename-save")
            }
            MaxTheme.text("Use 1 to 120 characters.", style: .caption)
        }
        .padding([.horizontal, .bottom], 12)
        .onAppear { renameFocused = true }
    }

    private func saveRename(id: String) {
        guard let title = validTitle else { return }
        renamingID = nil
        onRename(id, title)
    }

    /// A rounded `surfaceMuted` field with a clear button. Typing drives the
    /// engine search through `SideChatList.setQuery`, which debounces a typed
    /// query and loads at once when cleared.
    private var searchField: some View {
        HStack(spacing: 8) {
            MaxIcon.search.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .frame(width: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            TextField("Search chats", text: $searchText)
                .textFieldStyle(.plain)
                .autocorrectionDisabled()
                .accessibilityLabel("Search chats")
                .accessibilityIdentifier("chats-panel-search")
            if !searchText.isEmpty {
                Button {
                    searchText = ""
                } label: {
                    MaxIcon.close.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 12, height: 12)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Clear search")
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 8)
        .frame(height: 28)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
        )
        .onChange(of: searchText) { _, newValue in
            list.setQuery(newValue)
        }
    }

    private var emptyText: some View {
        MaxTheme.text(
            sideChatSearchQuery(searchText) == nil
                ? "Chats you start show up here." : "No chats match your search.",
            style: .caption
        )
        .padding(.horizontal, 8)
    }

    /// A failed load, rename or delete, in words; the next load or search retries.
    private func failureLine(_ failure: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 12, height: 12)
                .frame(width: 18)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(failure, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 8)
        .accessibilityElement(children: .combine)
    }

    /// One chat: its title over a one-line preview. Selecting it opens the
    /// chat; the context menu renames or deletes it, and ⌫ on the focused
    /// row asks to delete it.
    private func row(_ chat: DrawerSideChat, now: Date) -> some View {
        let time = chat.activityAt.map {
            relativeTimeText($0, now: now, calendar: calendar, locale: locale)
        }
        let isSelected = chat.id == selectedChatID
        return Button {
            onOpen(chat.id)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(chat.title, style: .body)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    if let time {
                        MaxTheme.verbatim(time, style: .caption, color: .textSecondary)
                            .lineLimit(1)
                            .fixedSize(horizontal: true, vertical: false)
                    }
                    // The schedule glyph in its fixed trailing slot (task 596),
                    // the same slot the iPhone drawer keeps, so a schedule's
                    // row looks the same in both lists.
                    ScheduleChatIcon(isScheduled: chat.isScheduleHome)
                    if chat.pinned == true { MaxIcon.pin.view(size: 12).accessibilityHidden(true) }
                }
                if let preview = chat.preview {
                    MaxTheme.verbatim(preview, style: .caption, color: .textSecondary)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 8)
            .padding(.trailing, 8)
            .padding(.vertical, 6)
            .macRowSelection(isSelected)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if list.canPin {
                Button(pinToggleTitle(chat)) { Task { await list.togglePin(chat) } }
            }
            Button("Rename…") { beginRename(chat) }
                .accessibilityIdentifier("chats-panel-rename")
            Button("Delete chat…", role: .destructive) { deletingChat = chat }
        }
        .onDeleteCommand {
            deletingChat = chat
        }
        .accessibilityLabel(accessibilityLabel(chat, time: time))
        .accessibilityIdentifier("chats-panel-row-\(chat.id)")
        .accessibilityHint("Opens the chat")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityActions {
            if list.canPin {
                Button(pinToggleTitle(chat)) { Task { await list.togglePin(chat) } }
            }
        }
        .accessibilityAction(named: "Rename") {
            beginRename(chat)
        }
        .accessibilityAction(named: "Delete chat") {
            deletingChat = chat
        }
    }

    /// New chat, pinned at the panel's foot.
    private var newChatRow: some View {
        Button(action: onNewChat) {
            HStack(spacing: 8) {
                MaxIcon.squarePlus.view(size: 16)
                    .accessibilityHidden(true)
                MaxTheme.text("New chat", style: .body)
                Spacer(minLength: 0)
            }
            .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
            .padding(.horizontal, 16)
            .frame(height: 40)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("New chat"))
        .accessibilityIdentifier("chats-panel-new-chat")
    }

    /// The title, preview and time VoiceOver reads, naming a schedule's home
    /// chat as scheduled work before its title.
    private func accessibilityLabel(_ chat: DrawerSideChat, time: String?) -> String {
        let title = chat.isScheduleHome
            ? String(localized: "Scheduled work: \(chat.title)") : chat.title
        return [title, chat.preview, time].compactMap { $0 }.joined(separator: ". ")
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }
}

extension View {
    /// The quiet selection of `docs/design.md`: a `surfaceMuted` rounded
    /// fill behind the row, never the accent.
    func macRowSelection(_ isSelected: Bool) -> some View {
        background {
            if isSelected {
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(MaxTheme.ColorToken.surfaceMuted.color)
            }
        }
    }
}
