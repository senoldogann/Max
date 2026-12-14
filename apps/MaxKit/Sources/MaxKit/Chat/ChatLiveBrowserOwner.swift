#if os(macOS)
    import SwiftUI

    /// The open chat owns this stream for its browsing run, independent of
    /// whether the transcript card or the inspector is rendering the frame.
    struct ChatLiveBrowserOwner: View {
        let model: LiveViewModel
        @State private var ownsStream = false

        var body: some View {
            Color.clear
                .allowsHitTesting(false)
                .accessibilityHidden(true)
                .task {
                    guard !Task.isCancelled, !ownsStream else { return }
                    ownsStream = true
                    await model.start()
                }
                .onDisappear {
                    guard ownsStream else { return }
                    ownsStream = false
                    Task { await model.stop() }
                }
        }
    }
#endif
