import Foundation
import MaxKit
import SwiftUI

/// The maxd the iOS app talks to, or why it cannot.
///
/// Pairing over Tailscale is not built yet, so a device is always
/// unavailable. The Simulator shares the Mac's loopback and filesystem, so
/// a Simulator build reads the same local device token file the Mac app
/// reads and connects to maxd on loopback; the lead passes the data
/// directory with `SIMCTL_CHILD_MAX_DATA_DIR`. That code is compiled only
/// for the Simulator, so a device build has no path to the token file.
enum IOSConnection {
    case connected(MaxClient)
    /// maxd did not answer, but the chat can still open on its cached history.
    case offline(ChatSession, String)
    case unavailable(String)

    /// Reads the local device token in the Simulator; unavailable on a device.
    static func connect() -> IOSConnection {
        #if targetEnvironment(simulator)
            guard let engineURL = URL(string: "http://127.0.0.1:8770") else {
                preconditionFailure("the engine URL literal is invalid")
            }
            do {
                let token = try LocalDeviceToken.read(
                    dataDirectory: LocalDeviceToken.defaultDataDirectory()
                )
                return .connected(
                    MaxClient(baseURL: engineURL, deviceToken: token, session: .shared)
                )
            } catch {
                return .unavailable(error.localizedDescription)
            }
        #else
            return .unavailable(String(localized: "Pair this iPhone with Max on your Mac."))
        #endif
    }

    /// Why there is no connection, or nil when connected.
    var unavailableReason: String? {
        switch self {
        case .connected:
            return nil
        case .offline(_, let reason), .unavailable(let reason):
            return reason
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
