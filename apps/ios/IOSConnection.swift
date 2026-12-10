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
    case connected(MaxClient)
    /// No paired token: show the pairing screen.
    case unpaired
    /// The engine's API version does not match this app; the message says which side to update.
    case needsUpdate(String)
    case unavailable(String)

    /// The paired connection when a token is stored, else the Simulator's
    /// local connection, else unpaired.
    static func connect() -> IOSConnection {
        if let credentials = PairedDeviceStore.load() {
            return .connected(
                MaxClient(
                    baseURL: credentials.baseURL,
                    deviceToken: credentials.token,
                    session: .shared
                )
            )
        }
        #if targetEnvironment(simulator)
            guard let engineURL = URL(string: "http://127.0.0.1:8770") else {
                preconditionFailure("the engine URL literal is invalid")
            }
            if let token = try? LocalDeviceToken.read(
                dataDirectory: LocalDeviceToken.defaultDataDirectory()
            ) {
                return .connected(
                    MaxClient(baseURL: engineURL, deviceToken: token, session: .shared)
                )
            }
            return .unpaired
        #else
            return .unpaired
        #endif
    }

    /// Reads the engine's API version for a client the app just built.
    ///
    /// Only a mismatch asks for an update. A Mac that does not answer, an
    /// engine that answers without a version the app can read and a refused
    /// token all keep today's behaviour: the chat opens on its cached history
    /// and shows its own errors.
    static func checked(_ client: MaxClient) async -> IOSConnection {
        let result: Result<VersionOut, Error>
        do {
            result = .success(try await client.serverInfo())
        } catch {
            result = .failure(error)
        }
        switch versionHandshake(result) {
        case .compatible, .unreachable, .unreadable:
            return .connected(client)
        case .updateMac(let engine, let app):
            return .needsUpdate(
                String(
                    localized: "Update Max on the Mac. The engine speaks API version \(engine); this app speaks \(app)."
                )
            )
        case .updateApp(let engine, let app):
            return .needsUpdate(
                String(
                    localized: "Update this app. This app speaks API version \(app); the engine speaks \(engine)."
                )
            )
        }
    }

    /// Why there is no usable connection, or nil when there is one.
    var unavailableReason: String? {
        switch self {
        case .unavailable(let reason), .needsUpdate(let reason):
            return reason
        case .connected, .unpaired:
            return nil
        }
    }
}

/// One centered line with the reason there is no connection, under a plug icon.
struct IOSUnavailableView: View {
    let reason: String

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
        }
        .padding(MaxTheme.Spacing.screenMargin)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(MaxTheme.ColorToken.background.color)
        .accessibilityElement(children: .combine)
    }
}
