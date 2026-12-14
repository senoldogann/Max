import MaxKit
import SwiftUI

/// Max's mascot in one of its Mac places: the chat's inspector while it is
/// open, else the chat column. The placement decides which, so the window
/// shows it in exactly one place.
///
/// The open chat's run is read here, not in the root or the inspector, so a
/// run moving on redraws the mascot alone — `MacSidebarLiveIdentity`'s rule.
/// The size and disc come from Appearance settings, as they did in the
/// sidebar.
struct MacMascot: View {
    let session: ChatSession
    let placement: ChatMascotPlacement
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        AvatarView(
            state: session.avatarState,
            size: appearance.tokens.avatarDiameter,
            background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
            onReactionFinished: { session.reactionFinished($0) }
        )
        .accessibilityIdentifier(placement.accessibilityIdentifier)
    }
}
