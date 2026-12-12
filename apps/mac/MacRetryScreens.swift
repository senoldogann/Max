import MaxKit
import SwiftUI

/// The screens a connect can stop on, each a shared `MaxStateView` centered in
/// the detail column, on the window background.
///
/// The app checks the engine at launch and whenever the engine install says
/// it is ready again; the "Try again" action reruns the root's `connect()`,
/// so the owner never has to quit and reopen the app after Max comes back.

/// The first connect, before anything answered: a spinner and one line, with
/// no retry, because nothing has failed yet.
struct MacStartingScreen: View {
    var body: some View {
        VStack(spacing: 8) {
            ProgressView()
                .controlSize(.small)
            MaxTheme.text("Starting Max…", style: .caption)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityElement(children: .combine)
    }
}

/// The engine's API version and this app's do not match: either Max is still
/// updating its background part, or this copy of the app is the older one.
struct MacUpdateScreen: View {
    let side: UpdateSide
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        MacCenteredState {
            switch side {
            case .mac:
                MaxStateView(
                    icon: .alert, title: "Max needs an update",
                    message: "Max updates itself in the background. Try again in a moment.",
                    action: tryAgain
                )
            case .app:
                MaxStateView(
                    icon: .alert, title: "Update this app",
                    message: "This copy of Max is older than the one running in the background. Install the latest Max, then try again.",
                    action: tryAgain
                )
            }
        }
    }

    private var tryAgain: MaxStateAction {
        MaxStateAction(title: "Try again", isRunning: isRetrying, perform: onTryAgain)
    }
}

/// Max did not answer on this Mac, with what the owner can do about it.
struct MacNotRunningScreen: View {
    let problem: LocalEngineProblem
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        MacCenteredState {
            MaxStateView(
                icon: .plug, title: "Max is not running", failure: problem.text,
                action: MaxStateAction(title: "Try again", isRunning: isRetrying, perform: onTryAgain)
            )
            .accessibilityIdentifier("engine-not-running")
        }
    }
}

/// Centers one state in the detail column, slightly above the middle where
/// the eye lands, on the window background.
private struct MacCenteredState<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            Spacer(minLength: 0)
            content
            Spacer(minLength: 0)
            Spacer(minLength: 0)
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
    }
}
