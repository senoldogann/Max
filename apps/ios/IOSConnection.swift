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
/// directory with `SIMCTL_CHILD_MAX_DATA_DIR`, and the UI tests a test
/// maxd's port with `MAX_PORT` (`LocalEngine`). That code is compiled only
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
    /// Nil when the pairing itself could not be read.
    case unavailable(String, ConnectionAttemptTransition?)

    /// The paired connection when a token is stored, else the Simulator's
    /// local connection, else unpaired. In the Simulator a missing token
    /// file means unpaired, so pasting a pairing link works there. A
    /// Keychain or token file failure is logged by its store and shown in
    /// the owner's words, never as the system's error.
    static func connect() -> IOSConnection {
        let stored: PairedCredentials?
        do {
            stored = try PairedDeviceStore.load()
        } catch {
            return .unavailable(pairingUnreadableReason, nil)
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
            let engineURL = LocalEngine.baseURL(environment: ProcessInfo.processInfo.environment)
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
                return .unavailable(pairingUnreadableReason, nil)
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

    /// The connection as the live view sees it: offline is a short engine
    /// restart the live view waits out; unpaired and unavailable are not.
    var livePhase: LiveConnectionPhase {
        switch self {
        case .connected: return .connected
        case .offline: return .offline
        case .unpaired, .unavailable: return .unavailable
        }
    }

    /// The live client, or nil when no connection is open.
    var client: MaxClient? {
        if case .connected(let client, _) = self {
            return client
        }
        return nil
    }

    /// Whether the screens that need maxd can load: only a live client.
    var isConnected: Bool {
        if case .connected = self { return true }
        return false
    }

    /// Whether maxd rejected this iPhone's token, so nothing but pairing
    /// again can help: the root then shows that alone, without tabs.
    var isTokenRejected: Bool {
        if case .unavailable(_, .unavailableTokenRejected) = self { return true }
        return false
    }

    /// Why the app is unavailable after maxd rejected its token.
    static var tokenRejectedReason: String {
        String(localized: "Max on your Mac no longer accepts this iPhone. Pair it again to keep chatting.")
    }

    /// Why the app is unavailable when the stored pairing cannot be read,
    /// which on an iPhone mostly means it is still locked after a restart.
    static var pairingUnreadableReason: String {
        String(localized: "This iPhone couldn’t read its pairing with your Mac. Unlock your iPhone, then try again.")
    }

    /// Why pairing again stopped: the old pairing could not be removed.
    static var pairingNotRemovedReason: String {
        String(localized: "This iPhone couldn’t remove its old pairing. Unlock your iPhone, then try again.")
    }

    /// The sentence for an engine on another API version, naming the side
    /// to update, without version numbers or the engine's own name.
    static func updateReason(side: UpdateSide) -> String {
        switch side {
        case .mac:
            return String(localized: "Update Max on your Mac to keep working with this app.")
        case .app:
            return String(localized: "Update this app to keep working with Max on your Mac.")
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

    /// The heading a screen without a connection shows above the reason.
    var unavailableTitle: LocalizedStringResource {
        switch self {
        case .unavailable(_, .unavailableTailnet):
            return TailnetUnreachableCopy.title
        case .unavailable(_, .unavailableTokenRejected):
            return "This iPhone is no longer paired"
        case .unavailable(_, .unavailableUpdateNeeded):
            return "Update needed"
        case .unavailable(_, .waitingForPairing):
            return "Approve this iPhone on your Mac."
        case .unavailable(_, .unavailableHTTPError), .unavailable(_, .unavailableOtherError):
            return "Max isn’t available"
        case .unavailable(_, nil):
            return "Can’t read the pairing"
        case .offline, .unavailable(_, .openOffline), .unavailable(_, .openChat):
            return "Can’t reach Max"
        case .connected, .unpaired:
            return "Not connected"
        }
    }

    /// The icon of that screen: the plug for a connection that is down or
    /// gone, the alert for one that answered with a problem.
    var unavailableIcon: MaxIcon {
        switch self {
        case .unavailable(_, .unavailableUpdateNeeded), .unavailable(_, .unavailableHTTPError),
            .unavailable(_, .unavailableOtherError), .unavailable(_, nil):
            return .alert
        case .connected, .unpaired, .offline, .unavailable:
            return .plug
        }
    }

    /// The way back a screen without a session offers, from the
    /// transition that left the app without one. While offline the chat
    /// keeps its cached history but the other screens have no session,
    /// so they try again; unavailable maps from the transition that made
    /// the app unavailable, and a pairing that could not be read tries
    /// again too, since unlocking the iPhone is usually all it needs; nil
    /// when connected or unpaired.
    var unavailableAction: UnavailableAction? {
        switch self {
        case .connected, .unpaired:
            return nil
        case .offline, .unavailable(_, nil):
            return MaxKit.unavailableAction(transition: .openOffline)
        case .unavailable(_, let transition?):
            return MaxKit.unavailableAction(transition: transition)
        }
    }
}

extension IOSConnection {
    /// The connection as the key a sheet follows, from MaxKit: a live one
    /// with its token and endpoint, one that is only away, or one only
    /// the owner can bring back. A reconnect to the same engine still
    /// reads as a change once it was away, and one onto another endpoint
    /// reads as a change even while it stays connected.
    var key: ConnectionKey {
        switch self {
        case .connected(let client, let token):
            return ConnectionKey(phase: .connected, token: token, endpoint: client.endpoint)
        case .offline:
            return ConnectionKey(phase: .offline, token: nil)
        case .unpaired, .unavailable:
            return ConnectionKey(phase: .closed, token: nil)
        }
    }
}

/// A button under the unavailable message: its title, whether its attempt
/// is running, and what it does.
struct IOSUnavailableButton {
    let title: LocalizedStringResource
    /// While true a spinner replaces the title and the button is disabled.
    let isRunning: Bool
    let perform: () -> Void
}

/// Why there is no connection, as the shared full-area state: an icon, a
/// short title, the reason in the owner's words and the way back, "Pair
/// again" for a rejected token or "Try again" for another failure.
struct IOSUnavailableView: View {
    /// Nil for a caller with no connection to describe (an unpaired page),
    /// which reads as "Not connected".
    let title: LocalizedStringResource?
    let reason: String
    let button: IOSUnavailableButton?
    var icon = MaxIcon.plug

    var body: some View {
        MaxStateView(
            icon: icon,
            title: title ?? "Not connected",
            failure: reason,
            action: button.map { button in
                MaxStateAction(title: button.title, isRunning: button.isRunning, perform: button.perform)
            }
        )
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(MaxTheme.ColorToken.background.color)
    }
}
