import MaxKit
import SwiftUI

/// The hooks of the Mac root that follow the chat's run.

/// Calls `onFinished` when the chat's run ends (or its chat was left).
struct ChatRunFinishedHook: ViewModifier {
    let session: ChatSession?
    let onFinished: () -> Void

    func body(content: Content) -> some View {
        content.onChange(of: session?.transcript.isRunning) { wasRunning, isRunning in
            if wasRunning == true && isRunning == false {
                onFinished()
            }
        }
    }
}
