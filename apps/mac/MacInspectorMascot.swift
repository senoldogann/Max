import MaxKit
import SwiftUI

/// The large mascot in the inspector header, while the inspector is
/// open over the chat (owner, 2026-12-16 21:38, task 897): the same
/// `AvatarView` and chat avatar state as the chat places, at the
/// size chosen in Appearance settings. That size tops out at 112 pt
/// and the panel never narrows under 280 pt, so the chosen size
/// always fits the panel. Its own view, so a run moving on redraws
/// only it, never the panel under it.
struct MacInspectorMascot: View {
    let session: ChatSession
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        AvatarView(
            state: session.avatarState,
            size: appearance.tokens.avatarDiameter,
            background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
            onReactionFinished: { session.reactionFinished($0) }
        )
        .allowsHitTesting(false)
        .accessibilityIdentifier(ChatMascotPlacement.inspectorHeader.accessibilityIdentifier)
    }
}
