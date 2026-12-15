import SwiftUI

extension View {
    /// Asks before deleting the chat `chat` holds, naming it, with Cancel
    /// first and a destructive Delete. Delete hands the chat's id to
    /// `onDelete`; either answer clears `chat`. An alert, not a
    /// confirmation dialog: shown as a popover a dialog drops its Cancel,
    /// and the way out of deleting a chat must always show. One alert for
    /// the iPhone drawer and the Mac sidebar, so both ask the same question.
    public func deleteChatConfirmation(
        chat: Binding<DrawerSideChat?>,
        onDelete: @escaping (String) -> Void
    ) -> some View {
        alert(
            Text(localized("Delete this chat?", table: "Chat")),
            isPresented: Binding(
                get: { chat.wrappedValue != nil },
                set: { isPresented in if !isPresented { chat.wrappedValue = nil } }
            ),
            presenting: chat.wrappedValue
        ) { presented in
            Button(role: .cancel) {} label: { Text("Cancel", tableName: "Shared", bundle: .module) }
            Button(role: .destructive) {
                chat.wrappedValue = nil
                onDelete(presented.id)
            } label: {
                Text("Delete", tableName: "Shared", bundle: .module)
            }
        } message: { presented in
            Text(localized("“\(presented.title)” will be deleted.", table: "Shared"))
        }
    }
}
