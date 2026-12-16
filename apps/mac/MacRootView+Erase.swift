import Foundation
import MaxKit

extension MacRootView {
    /// After the owner erased Max (recheck-386-r2, fix 3). The live chat
    /// still held the erased transcript: its next cache write put it back
    /// in the cache, a pending send rewrote its journal, and a reconnect
    /// handed it to the next chat. So the chat is shut down and forgets the
    /// cache and every journal once its last write is done, the list
    /// sessions go, and the window connects again from `.starting`, which
    /// hands nothing over. A connect already in flight sees the signal move
    /// and discards its chat, then this reconnect follows it.
    func afterOwnerErase() async {
        eraseGeneration += 1
        let erased = connection.session
        connection = .starting
        shareDrain.unbind()
        // The live models held through an offline spell hold the erased
        // session's last frames; the reconnect must not adopt them.
        heldLive = nil
        dropSessions()
        chatSearchText = ""
        // The share inbox clears with the erase (task 673), before
        // the reconnect binds a drain that could send its shares
        // into the erased engine. Settings started the same clear;
        // this waits for it rather than clearing twice.
        await shareDrain.clearInbox()
        await erased?.forgetAfterOwnerErase()
        await connect(request: .afterErase)
    }
}
