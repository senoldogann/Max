import SwiftUI

extension View {
    /// Asks before deleting the chat `chat` holds, naming it, with a
    /// destructive Delete and a Cancel. Delete hands the chat's id to
    /// `onDelete`; either answer clears `chat`. One dialog for the iPhone
    /// drawer and the Mac sidebar, so both ask the same question.
    public func deleteChatConfirmation(
        chat: Binding<DrawerSideChat?>,
        onDelete: @escaping (String) -> Void
    ) -> some View {
        confirmationDialog(
            Text(localized("Delete this chat?")),
            isPresented: Binding(
                get: { chat.wrappedValue != nil },
                set: { isPresented in if !isPresented { chat.wrappedValue = nil } }
            ),
            titleVisibility: .visible,
            presenting: chat.wrappedValue
        ) { presented in
            Button(role: .destructive) {
                chat.wrappedValue = nil
                onDelete(presented.id)
            } label: {
                Text("Delete", bundle: .module)
            }
            Button(role: .cancel) {} label: { Text("Cancel", bundle: .module) }
        } message: { presented in
            Text(localized("“\(presented.title)” will be deleted."))
        }
    }
}
