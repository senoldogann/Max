import Foundation
import MaxKit
import SwiftUI

/// The maxd the iOS app talks to, or why it cannot.
///
/// A paired iPhone connects to the stored https tailnet URL with its
/// Keychain token. An unpaired iPhone shows the pairing screen. The
/// Simulator shares the Mac's loopback and filesystem, so without a pairing
/// a Simulator build reads the same local device token file the Mac app
/// reads and connects to maxd on loopback; the lead passes the data
/// directory with `SIMCTL_CHILD_MAX_DATA_DIR`. That code is compiled only
/// for the Simulator, so a device build has no path to the token file.
enum IOSConnection {
    /// The client and the device token it holds, kept so a reconnect can
    /// tell a fresh token from the one maxd just rejected.
    case connected(MaxClient, String)
    /// No paired token: show the pairing screen.
    case unpaired
    /// maxd did not answer, but the chat can still open on its cached history.
    case offline(ChatSession, String)
    /// Unavailable with its reason and, when a connection attempt decided
    /// it, that attempt's transition, so the screen can offer pairing
    /// again for a rejected token without comparing localized strings.
    case unavailable(String, ConnectionAttemptTransition?)

    /// The paired connection when a token is stored, else the Simulator's
    /// local connection, else unpaired. In the Simulator a missing token
    /// file means unpaired, so pasting a pairing link works there; any other
    /// token file problem is shown as the reason.
    static func connect() -> IOSConnection {
        if let credentials = PairedDeviceStore.load() {
            return .connected(
                MaxClient(
                    baseURL: credentials.baseURL,
                    deviceToken: credentials.token,
                    session: .shared,
                    diagnostics: .shared
                ),
                credentials.token
            )
        }
        #if targetEnvironment(simulator)
            guard let engineURL = URL(string: "http://127.0.0.1:8770") else {
                preconditionFailure("the engine URL literal is invalid")
            }
            do {
                let token = try LocalDeviceToken.read(
                    dataDirectory: LocalDeviceToken.defaultDataDirectory()
                )
                return .connected(
                    MaxClient(baseURL: engineURL, deviceToken: token, session: .shared, diagnostics: .shared),
                    token
                )
            } catch LocalDeviceTokenError.missingFile {
                return .unpaired
            } catch {
                return .unavailable(error.localizedDescription, nil)
            }
        #else
            return .unpaired
        #endif
    }

    /// The device token the client holds, or nil without a client.
    var token: String? {
        if case .connected(_, let token) = self {
            return token
        }
        return nil
    }

    /// Why the app is unavailable after maxd rejected its token.
    static var tokenRejectedReason: String {
        String(
            localized: "Max on your Mac no longer accepts this iPhone. Pair it again to reconnect."
        )
    }

    /// Why there is no connection, or nil when connected.
    var unavailableReason: String? {
        switch self {
        case .connected, .unpaired:
            return nil
        case .offline(_, let reason), .unavailable(let reason, _):
            return reason
        }
    }

    /// Whether the unavailable screen offers pairing again: only when the
    /// transition that made the app unavailable was a rejected token.
    var offersRepairing: Bool {
        guard case .unavailable(_, let transition?) = self else {
            return false
        }
        return unavailableOffersRepairing(transition: transition)
    }
}

/// One centered line with the reason there is no connection, under a plug
/// icon. When maxd rejected the token, a "Pair again" button sits centered
/// under the message; `onPairAgain` is nil for every other reason.
struct IOSUnavailableView: View {
    let reason: String
    let onPairAgain: (() -> Void)?

    var body: some View {
        VStack(spacing: 12) {
            MaxIcon.plug.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(reason, style: .body, color: .textSecondary)
                .multilineTextAlignment(.center)
            if let onPairAgain {
                Button(action: onPairAgain) {
                    MaxTheme.text("Pair again", style: .body)
                        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                        .padding(.vertical, 10)
                        .background(
                            MaxTheme.ColorToken.surfaceMuted.color, in: Capsule()
                        )
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        // With the button, the children stay separate so VoiceOver reaches
        // it as a button named by its title; without it, icon and reason
        // read as one element.
        .accessibilityElement(children: onPairAgain == nil ? .combine : .contain)
    }
}
