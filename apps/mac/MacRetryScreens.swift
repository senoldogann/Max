import MaxKit
import SwiftUI

/// The two screens a launch can stop on, each with a way to try the engine again.
///
/// The app checks the engine once, at launch. Until now these screens were dead
/// ends: after starting the engine or updating Max the owner had to quit and
/// open the app again. The button reruns the root's `connect()`.
///
/// They are drawn here, on the window background and filling the detail column,
/// rather than with `ContentUnavailableView`, which lays itself out as a small
/// box on its own background.

/// "Update Max on the Mac" or "Update this app": the engine's API version and
/// this app's do not match.
struct MacUpdateScreen: View {
    let update: MacUpdate
    let isRetrying: Bool
    let onTryAgain: () -> Void

    /// The side the sentence names, so the title can never ask for the other.
    private var title: String {
        switch update.side {
        case .mac: return String(localized: "Update Max on the Mac")
        case .app: return String(localized: "Update this app")
        }
    }

    var body: some View {
        MacStoppedScreen(
            symbol: "arrow.down.circle",
            title: title,
            message: update.message,
            isRetrying: isRetrying,
            onTryAgain: onTryAgain
        )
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
        MacStoppedScreen(
            symbol: "bolt.horizontal.circle",
            title: String(localized: "Max's engine is not running on this Mac."),
            message: reason,
            isRetrying: isRetrying,
            onTryAgain: onTryAgain
        )
    }
}

/// One stopped screen: a glyph, a title, the reason and the retry button, on the
/// window background and filling the detail column.
struct MacStoppedScreen: View {
    let symbol: String
    let title: String
    let message: String
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: symbol)
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(title, style: .screenTitle, color: .textPrimary)
                .multilineTextAlignment(.center)
            MaxTheme.verbatim(message, style: .body, color: .textSecondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
            MacTryAgainButton(isRetrying: isRetrying, action: onTryAgain)
                .padding(.top, 4)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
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
