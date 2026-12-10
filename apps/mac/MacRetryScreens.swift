import SwiftUI

/// The two screens a launch can stop on, each with a way to try the engine again.
///
/// The app checks the engine once, at launch. Until now these screens were dead
/// ends: after starting the engine or updating Max the owner had to quit and
/// open the app again. The button reruns the root's `connect()`.

/// "Update Max": the engine's API version and this app's do not match.
struct MacUpdateScreen: View {
    /// The sentence that says which side to update.
    let message: String
    /// A retry is running: the button is disabled and shows progress.
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        ContentUnavailableView {
            Label("Update Max", systemImage: "arrow.down.circle")
        } description: {
            Text(message)
        } actions: {
            MacTryAgainButton(isRetrying: isRetrying, action: onTryAgain)
        }
    }
}

/// "Max's engine is not running on this Mac", with why there is no connection.
struct MacNotRunningScreen: View {
    /// Why there is no connection: a token it cannot read, or the reason the
    /// engine gave.
    let reason: String
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        ContentUnavailableView {
            Label(
                "Max's engine is not running on this Mac.",
                systemImage: "bolt.horizontal.circle"
            )
        } description: {
            Text(reason)
        } actions: {
            MacTryAgainButton(isRetrying: isRetrying, action: onTryAgain)
        }
    }
}

/// One retry control: the arrow and "Try again", a spinner instead of the arrow
/// while the retry runs, and disabled, so a second click cannot start a second
/// connect.
struct MacTryAgainButton: View {
    let isRetrying: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if isRetrying {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    Image(systemName: "arrow.clockwise")
                }
                Text("Try again")
            }
        }
        .disabled(isRetrying)
        .accessibilityLabel("Try again")
    }
}
