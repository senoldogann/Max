import MaxKit
import SwiftUI

/// The rows of the sidebar's "Chats" section: search, then every chat newest
/// first, with the open one marked. The root owns the list and the actions;
/// this only draws what `SideChatList` holds and collects a rename or a delete.
///
/// Text starts at `MacSidebarMetrics.labelInset`, the same inset as the
/// destination labels above, so the sidebar has one left edge.
struct MacSidebarChats: View {
    let list: SideChatList
    @Binding var searchText: String
    /// The chat shown in the Chat destination right now, or nil when another
    /// destination is showing; its row carries the selection.
    let selectedChatID: String?
    let onOpen: (String) -> Void
    let onRename: (String, String) -> Void
    let onDelete: (String) -> Void
    let onPin: (String, Bool) -> Void

    /// The chat being renamed, and the title the alert's field holds.
    @State private var renamingID: String?
    @State private var renameDraft = ""
    /// The chat the delete confirmation is asking about.
    @State private var deletingChat: DrawerSideChat?

    var body: some View {
        Group {
            searchField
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
        HStack(spacing: MacSidebarMetrics.iconGap) {
            MaxIcon.search.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .frame(width: MacSidebarMetrics.iconSize)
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
        .padding(.horizontal, MacSidebarMetrics.rowPadding)
        .frame(height: 28)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: MacSidebarMetrics.cornerRadius, style: .continuous)
        )
        .padding(.bottom, 4)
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
        .padding(.leading, MacSidebarMetrics.labelInset)
    }

    /// A failed load, rename or delete, in words; the next load or search retries.
    private func failureLine(_ failure: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: MacSidebarMetrics.iconGap) {
            MaxIcon.alert.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 12, height: 12)
                .frame(width: MacSidebarMetrics.iconSize)
                .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(failure, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, MacSidebarMetrics.rowPadding)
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
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(chat.title, style: .body)
                        .lineLimit(1)
                    if let preview = chat.preview {
                        MaxTheme.verbatim(preview, style: .caption)
                            .lineLimit(1)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if chat.pinned {
                    MaxIcon.pin.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 11, height: 11)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                        .accessibilityHidden(true)
                }
            }
            .padding(.leading, MacSidebarMetrics.labelInset)
            .padding(.trailing, MacSidebarMetrics.rowPadding)
            .padding(.vertical, 6)
            .macSidebarSelection(isSelected)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button(pinToggleTitle(pinned: chat.pinned, locale: .current)) {
                onPin(chat.id, !chat.pinned)
            }
            Button("Rename…") { beginRename(chat) }
            Button("Delete chat…", role: .destructive) { deletingChat = chat }
        }
        .onDeleteCommand {
            deletingChat = chat
        }
        .accessibilityLabel(chat.preview.map { "\(chat.title). \($0)" } ?? chat.title)
        .accessibilityHint("Opens the chat")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityAction(named: Text(pinToggleTitle(pinned: chat.pinned, locale: .current))) {
            onPin(chat.id, !chat.pinned)
        }
        .accessibilityAction(named: "Rename") {
            beginRename(chat)
        }
        .accessibilityAction(named: "Delete chat") {
            deletingChat = chat
        }
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }
}
