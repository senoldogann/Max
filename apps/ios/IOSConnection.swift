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
        let stored: PairedCredentials?
        do {
            stored = try PairedDeviceStore.load()
        } catch {
            return .unavailable(ownerFacingErrorText(for: error), nil)
        }
        if let credentials = stored {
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
                return .unavailable(ownerFacingErrorText(for: error), nil)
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

    /// The sentence for an engine on another API version, naming the side
    /// to update with both versions, in the same words as the Mac app.
    static func updateReason(side: UpdateSide, engineAPIVersion: Int) -> String {
        let app = ClientVersion.current.apiVersion
        switch side {
        case .mac:
            return String(
                localized: "Update Max on the Mac. The engine speaks API version \(engineAPIVersion); this app speaks \(app)."
            )
        case .app:
            return String(
                localized: "Update this app. This app speaks API version \(app); the engine speaks \(engineAPIVersion)."
            )
        }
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

    /// The heading a screen without a connection shows above the reason,
    /// or nil when the reason speaks for itself. The tailnet failure is
    /// the one state whose reason alone leaves the owner guessing which
    /// switch to turn on.
    var unavailableTitle: LocalizedStringResource? {
        switch self {
        case .unavailable(_, .unavailableTailnet):
            return TailnetUnreachableCopy.title
        case .connected, .unpaired, .offline, .unavailable:
            return nil
        }
    }

    /// The way back a screen without a session offers, from the
    /// transition that left the app without one. While offline the chat
    /// keeps its cached history but the other screens have no session,
    /// so they try again; unavailable maps from the transition that made
    /// the app unavailable; nil when connected, unpaired, or no attempt
    /// decided it.
    var unavailableAction: UnavailableAction? {
        switch self {
        case .connected, .unpaired, .unavailable(_, nil):
            return nil
        case .offline:
            return MaxKit.unavailableAction(transition: .openOffline)
        case .unavailable(_, let transition?):
            return MaxKit.unavailableAction(transition: transition)
        }
    }
}

/// A button under the unavailable message: its title and what it does.
struct IOSUnavailableButton {
    let title: LocalizedStringResource
    let perform: () -> Void
}

/// One centered line with the reason there is no connection, under a plug
/// icon, with the way back as a centered button when there is one: "Pair
/// again" for a rejected token, "Try again" for another failure.
struct IOSUnavailableView: View {
    let title: LocalizedStringResource?
    let reason: String
    let button: IOSUnavailableButton?

    var body: some View {
        VStack(spacing: 12) {
            MaxIcon.plug.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            if let title {
                MaxTheme.text(title, style: .rowTitle)
                    .multilineTextAlignment(.center)
                    .accessibilityIdentifier("unavailable-title")
            }
            MaxTheme.verbatim(reason, style: .body, color: .textSecondary)
                .multilineTextAlignment(.center)
                .accessibilityIdentifier("unavailable-reason")
            if let button {
                Button(action: button.perform) {
                    MaxTheme.text(button.title, style: .body)
                        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                        .padding(.vertical, 10)
                        .background(
                            MaxTheme.ColorToken.surfaceMuted.color, in: Capsule()
                        )
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("unavailable-button")
            }
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        // With a button, the children stay separate so VoiceOver reaches
        // it as a button named by its title; without it, icon and reason
        // read as one element.
        .accessibilityElement(children: button == nil ? .combine : .contain)
    }
}
