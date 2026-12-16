import MaxKit
import SwiftUI

/// The screens a connect can stop on, centered in the detail column on the
/// window background (`docs/mac-design.md`, "Onboarding, offline and update
/// screens"): a sleeping Max above "Max is not running", or the update state,
/// with the shared copy and one filled Retry pill.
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
        .accessibilityIdentifier("engine-starting")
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
            MacRetryScreen(
                avatarState: nil, title: title, message: message,
                isRetrying: isRetrying, onTryAgain: onTryAgain
            )
        }
        .accessibilityIdentifier("engine-needs-update")
    }

    private var title: LocalizedStringResource {
        switch side {
        case .mac: "Max needs an update"
        case .app: "Update this app"
        }
    }

    private var message: String {
        switch side {
        case .mac:
            String(localized: "Max updates itself in the background. Try again in a moment.")
        case .app:
            String(
                localized:
                    "This copy of Max is older than the one running in the background. Install the latest Max, then try again."
            )
        }
    }
}

/// Max did not answer on this Mac, with what the owner can do about it.
/// The one avatar state: the sleeping mascot over the title, because Max
/// itself is asleep here; the other connection screens keep their icon
/// (task 665). "Try again" is the filled accent pill, the one way back.
struct MacNotRunningScreen: View {
    let problem: LocalEngineProblem
    let isRetrying: Bool
    let onTryAgain: () -> Void

    var body: some View {
        MacCenteredState {
            MacRetryScreen(
                avatarState: .sleeping, title: "Max is not running", message: problem.text,
                isRetrying: isRetrying, onTryAgain: onTryAgain
            )
            .accessibilityIdentifier("engine-not-running")
        }
    }
}

/// The state itself: the sleeping mascot where the app is broken, the title
/// and detail centered in the column, and the one accent pill to retry.
private struct MacRetryScreen: View {
    let avatarState: AvatarState?
    let title: LocalizedStringResource
    let message: String
    let isRetrying: Bool
    let onTryAgain: () -> Void
    @Environment(AppearanceSettingsStore.self) private var appearance: AppearanceSettingsStore?

    var body: some View {
        VStack(spacing: 0) {
            if let avatarState {
                AvatarView(
                    state: avatarState, size: 96,
                    background: appearance.tokens.avatarBackground.map { Color(pair: $0) },
                    onReactionFinished: { _ in }
                )
                .accessibilityHidden(true)
            }
            MaxTheme.text(title, style: .rowTitle)
                .multilineTextAlignment(.center)
                .padding(.top, avatarState == nil ? 0 : 12)
            MaxTheme.verbatim(message, style: .rowSubtitle)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            Button(action: onTryAgain) {
                ZStack {
                    Text("Try again")
                        .opacity(isRetrying ? 0 : 1)
                    if isRetrying {
                        ProgressView().controlSize(.small)
                    }
                }
            }
            .buttonStyle(MacPrimaryButtonStyle())
            .disabled(isRetrying)
            .padding(.top, 20)
            .accessibilityIdentifier("state-action")
        }
        .frame(maxWidth: MaxStateMetrics.textWidth)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .contain)
    }
}

/// Centers one state in the detail column, slightly above the middle where
/// the eye lands, on the window background.
private struct MacCenteredState<Content: View>: View {
    let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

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
