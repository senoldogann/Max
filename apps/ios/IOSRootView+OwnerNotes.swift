import MaxKit
import SwiftUI

/// The onboarding question's wiring on the root: it starts once the connection
/// is usable and shows as a sheet while it has something to ask.
extension IOSRootView {

    /// Decides whether to ask on this connection. A session that is already
    /// asking or saving is kept, so a reconnect never swaps the sheet under
    /// the owner's typing; any other is replaced, since its client may be the
    /// one a rejected token belonged to.
    func startOwnerNotes(client: MaxClient) async {
        if let current = ownerNotes, current.stage == .asking || current.stage == .saving {
            return
        }
        let session = OwnerNotesSession(client: client, defaults: .standard)
        ownerNotes = session
        await session.start()
    }

    /// True while the question is showing. Swiping the sheet away counts as
    /// Skip, so it does not come straight back.
    var ownerNotesPresented: Binding<Bool> {
        Binding(
            get: { ownerNotes.map { $0.stage == .asking || $0.stage == .saving } ?? false },
            set: { isPresented in
                if !isPresented { ownerNotes?.skip() }
            }
        )
    }
}
