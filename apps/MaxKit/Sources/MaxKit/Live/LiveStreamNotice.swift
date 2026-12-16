import Foundation
import SwiftUI

/// The sentence a live view shows when its stream fails: what happened and
/// what the owner can do, never a WebSocket close code, a frame-format
/// message or maxd's own error text (those stay in the error's description
/// for the logs).
///
/// The engine's coded refusals name their cause (Screen Recording not
/// allowed, the Mac locked or asleep); a rejected token and a failed HTTP
/// or network call read as everywhere else in the app; anything else is
/// "The live view stopped.", with a Try again beside it.
public func liveStreamErrorText(for error: Error) -> String {
    if let liveError = error as? LiveClientError {
        switch liveError {
        case .codedError(let code, _):
            return liveCodedErrorText(code: code)
        case .unauthorized:
            return ownerFacingText(for: .notPaired)
        case .serverError, .closed, .invalidMessage:
            return liveStoppedText
        }
    }
    if error is URLError || error is MaxClientError {
        return ownerFacingErrorText(for: error)
    }
    return liveStoppedText
}

private var liveStoppedText: String {
    String(localized: "The live view stopped.", table: "Live", bundle: .module)
}

/// The owner's words for one coded live-view refusal from the engine.
private func liveCodedErrorText(code: String) -> String {
    switch code {
    case "screen_recording_required":
        return String(
            localized: "Max needs Screen Recording permission on the Mac. Open System Settings, then Privacy & Security, then Screen & System Audio Recording, allow Max, and try again.", table: "Live",
            bundle: .module
        )
    case "desktop_locked":
        return String(
            localized: "The Mac screen is locked. Unlock the Mac to see its desktop.", table: "Live",
            bundle: .module
        )
    case "display_asleep":
        return String(
            localized: "The Mac display is asleep. Wake the Mac to see its desktop.", table: "Live",
            bundle: .module
        )
    default:
        return String(
            localized: "The Mac desktop is unavailable right now.", table: "Live",
            bundle: .module
        )
    }
}

/// What a live frame shows instead of a picture: a wait, or a failure with
/// a way to try again.
enum LiveStreamNoticeKind {
    case waiting(LocalizedStringResource)
    case failed(String)
}

/// The panel over a live frame that has no picture: a `surfaceMuted` card
/// filling the frame, so the words never sit on the black video layer, with
/// one centered `caption` line and, for a failure, the shared 44 pt
/// "Try again" capsule.
struct LiveStreamNotice: View {
    let kind: LiveStreamNoticeKind
    let retry: MaxStateAction

    var body: some View {
        VStack(spacing: 12) {
            switch kind {
            case .waiting(let message):
                ProgressView()
                    .controlSize(.small)
                MaxTheme.text(message, style: .caption)
                    .multilineTextAlignment(.center)
            case .failed(let message):
                MaxTheme.verbatim(message, style: .caption)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                MaxStateButton(action: retry)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(
            MaxTheme.ColorToken.surfaceMuted.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard, style: .continuous)
        )
        .accessibilityElement(children: .contain)
    }
}
