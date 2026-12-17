import AppIntents
import SwiftUI
import WidgetKit

/// The Ask Max control (task 456): Control Center on the iPhone and
/// the Mac control, one source for both extensions. It opens Max
/// with the composer focused and carries no text.
///
/// The action is the system's `OpenURLIntent` on the compose link,
/// not a Max intent: this extension links only MaxKitCore, and an
/// intent defined here would run in the extension's process, where
/// `MaxDeepLinkInbox` is not the app's. The link lands in the root
/// view's deep-link handler like the widget's Ask Max button, and
/// waits there for the chat session on a cold start.
struct AskMaxControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "dev.senoldogan.max.ask") {
            ControlWidgetButton(action: OpenURLIntent(Self.composeURL)) {
                // The monochrome Lucide message-circle, a template
                // asset copied here because the extension cannot see
                // MaxKit's catalog (owner decision, 2026-12-16).
                Label("Ask Max", image: "AskMaxIcon")
            }
        }
        .displayName("Ask Max")
        .description("Open Max with the composer focused.")
    }

    /// The compose link `MaxWidgetLink.ask` spells; the control
    /// needs the non-optional URL the intent takes.
    private static var composeURL: URL {
        guard let url = MaxWidgetLink.ask else {
            preconditionFailure("The compose link does not parse")
        }
        return url
    }
}
