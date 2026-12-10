import MaxKit
import SwiftUI

/// The rows of the sidebar's "Chats" section: search, then the side chats
/// newest first, without the open one. The root owns the list and the actions; this only
/// draws what `SideChatList` holds and collects a rename.
struct MacSidebarChats: View {
    let list: SideChatList
    @Binding var searchText: String
    let onOpen: (String) -> Void
    let onRename: (String, String) -> Void

    /// The chat being renamed, and the title the alert's field holds.
    @State private var renamingID: String?
    @State private var renameDraft = ""

    var body: some View {
        Group {
            searchField
            if list.rows.isEmpty {
                emptyText
            } else {
                ForEach(list.rows) { chat in
                    row(chat)
                }
            }
            if let failure = list.failure {
                MaxTheme.verbatim(failure, style: .caption, color: .destructive)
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
    }

    /// Typing drives the engine search through `SideChatList.setQuery`,
    /// which debounces a typed query and loads at once when cleared.
    private var searchField: some View {
        HStack(spacing: 6) {
            MaxIcon.search.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 14, height: 14)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            TextField("Search chats", text: $searchText)
                .textFieldStyle(.plain)
                .autocorrectionDisabled()
                .accessibilityLabel("Search chats")
        }
        .onChange(of: searchText) { _, newValue in
            list.setQuery(newValue)
        }
    }

    private var emptyText: some View {
        MaxTheme.text(
            sideChatSearchQuery(searchText) == nil
                ? "Chats you start show up here." : "No chats match your search.",
            style: .rowSubtitle,
            color: .textSecondary
        )
    }

    /// One chat: its title over a one-line preview. Selecting it opens the
    /// chat; the context menu renames it.
    private func row(_ chat: DrawerSideChat) -> some View {
        Button {
            onOpen(chat.id)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(chat.title, style: .body)
                    .lineLimit(1)
                if let preview = chat.preview {
                    MaxTheme.verbatim(preview, style: .rowSubtitle, color: .textSecondary)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button("Rename…") { beginRename(chat) }
        }
        .accessibilityLabel(chat.preview.map { "\(chat.title). \($0)" } ?? chat.title)
        .accessibilityHint("Opens the chat")
        .accessibilityAction(named: "Rename") {
            beginRename(chat)
        }
    }

    private func beginRename(_ chat: DrawerSideChat) {
        renameDraft = chat.title
        renamingID = chat.id
    }
}
