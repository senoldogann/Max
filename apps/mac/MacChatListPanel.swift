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

    /// The chat being renamed, and the title the alert's field holds.
    @State private var renamingID: String?
    @State private var renameDraft = ""
    /// The chat the delete confirmation is asking about.
    @State private var deletingChat: DrawerSideChat?

    var body: some View {
        VStack(spacing: 0) {
            searchField
                .padding([.horizontal, .top], 12)
                .padding(.bottom, 8)
            ScrollView {
                VStack(spacing: 2) {
                    if let failure = list.failure {
                        failureLine(failure)
                    }
                    if list.rows.isEmpty {
                        emptyText
                    } else {
                        ForEach(list.rows) { chat in
                            row(chat)
                        }
                    }
                }
                .padding(.horizontal, 8)
                .padding(.bottom, 8)
            }
            Divider()
            newChatRow
        }
        .frame(width: MaxTheme.Spacing.chatListPanelWidth, height: 440)
        .background(MaxTheme.ColorToken.surface.color)
        .alert(
            "Rename chat",
            isPresented: Binding(
                get: { renamingID != nil },
                set: { isPresented in if !isPresented { renamingID = nil } }
            )
        ) {
            TextField("Title", text: $renameDraft)
                .accessibilityLabel("Chat title")
            Button("Cancel", role: .cancel) { renamingID = nil }
            Button("Save") {
                let id = renamingID
                renamingID = nil
                if let id { onRename(id, renameDraft) }
            }
        } message: {
            MaxTheme.text("Use 1 to 120 characters.", style: .caption)
        }
        .deleteChatConfirmation(chat: $deletingChat, onDelete: onDelete)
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
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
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
    private func row(_ chat: DrawerSideChat) -> some View {
        let isSelected = chat.id == selectedChatID
        return Button {
            onOpen(chat.id)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    MaxTheme.verbatim(chat.title, style: .body)
                        .lineLimit(1)
                    if chat.isScheduleHome {
                        ScheduleChatBadge()
                    }
                }
                if let preview = chat.preview {
                    MaxTheme.verbatim(preview, style: .caption)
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
            Button("Rename…") { beginRename(chat) }
            Button("Delete chat…", role: .destructive) { deletingChat = chat }
        }
        .onDeleteCommand {
            deletingChat = chat
        }
        .accessibilityLabel(accessibilityLabel(chat))
        .accessibilityHint("Opens the chat")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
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

    /// The title and preview VoiceOver reads, naming a schedule's home
    /// chat as scheduled work before its title.
    private func accessibilityLabel(_ chat: DrawerSideChat) -> String {
        let title = chat.isScheduleHome
            ? String(localized: "Scheduled work: \(chat.title)") : chat.title
        return chat.preview.map { "\(title). \($0)" } ?? title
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
