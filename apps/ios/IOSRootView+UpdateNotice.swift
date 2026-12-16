import MaxKit
import SwiftUI

/// A tap on the notice that a 426 refused the owner's answer. The decision
/// is `updateNoticeTapAction` in MaxKit; this adapter only carries it out.
/// The tap never forces the update-needed state and never cuts a reply
/// that is streaming: a connected app keeps every session.
extension IOSRootView {

    /// The connection's kind as the tap decision reads it. Unpaired never
    /// reaches the root, and reads as unavailable.
    var updateNoticeTapConnection: UpdateNoticeTapConnection {
        switch connection {
        case .connected:
            return .connected
        case .offline:
            return .offline
        case .unavailable, .unpaired:
            return .unavailable
        }
    }

    /// Whether the update-needed screen is up: the versions differ, and a
    /// tapped push must not open Approvals over it (task 532).
    var isUpdateScreenShowing: Bool {
        if case .unavailable(_, .unavailableUpdateNeeded) = connection {
            return true
        }
        return false
    }

    /// Whether a connect or reconnect is running: the first connect of
    /// this root, or one the reconnect machine let through.
    var isAttemptInFlight: Bool {
        isFirstConnectRunning || reconnectMachine.isConnecting
    }

    /// Carries out the decision for one tap. The reconnect branch asks the
    /// gate in the same main-actor run that read it idle, so the request
    /// always runs now: the tap never queues a trigger, and never replaces
    /// one already queued (a rejected token's included).
    func handleUpdateNoticeTap() {
        let action = updateNoticeTapAction(
            connection: updateNoticeTapConnection,
            isAttemptInFlight: isAttemptInFlight
        )
        switch action {
        case .checkVersionThenOpen:
            guard case .connected(let client, _) = connection else { return }
            Task { await checkVersionThenOpenApprovals(client: client) }
        case .reconnectThenOpen:
            opensApprovalsAfterAttempt = true
            // The else cannot run: this action is only chosen when no
            // attempt is in flight, which includes the machine being
            // idle, and nothing awaits between that reading and this
            // request in the same main-actor turn, so the machine always
            // lets it through now.
            guard case .run = reconnectMachine.apply(.request(.engineBack)) else { return }
            Task { await runReconnects(from: .engineBack) }
        case .openWhenAttemptEnds:
            opensApprovalsAfterAttempt = true
        case .nothing:
            break
        }
    }

    /// Asks the engine for its version with the client the app already
    /// has, keeping every session: a mismatch makes the app unavailable as
    /// the connect path does, a rejected token reconnects as one does and
    /// opens nothing, anything else opens Approvals. A connect or
    /// reconnect that replaced the client while the check ran decides
    /// instead, as if the tap had come during it. Where the check lands
    /// is `updateNoticeVersionLanding` in MaxKit.
    private func checkVersionThenOpenApprovals(client: MaxClient) async {
        let server: Result<VersionOut, any Error>
        do {
            server = .success(try await client.serverInfo())
        } catch {
            server = .failure(error)
        }
        let isSameClient: Bool
        if case .connected(let current, _) = connection {
            isSameClient = current === client
        } else {
            isSameClient = false
        }
        let landing = updateNoticeVersionLanding(
            isSameClient: isSameClient,
            verdict: updateNoticeVersionVerdict(server: server, client: .current)
        )
        switch landing {
        case .openApprovals:
            presentProfile(segment: .approvals)
        case .unavailable(let side):
            becomeUnavailable(
                reason: IOSConnection.updateReason(side: side),
                transition: .unavailableUpdateNeeded(side)
            )
        case .tokenRejected:
            Task { await reconnect(trigger: .tokenRejected(currentToken)) }
        case .deferToAttempt:
            opensApprovalsAfterAttempt = true
            openApprovalsIfTapWaits()
        }
    }

    /// The root's first connect. When it ends, however it ended, a tap on
    /// the update notice waiting for it gets its turn.
    func runFirstConnect() async {
        await connectAndStart()
        isFirstConnectRunning = false
        openApprovalsIfTapWaits()
    }

    /// Consumes a waiting tap once no attempt is running: Approvals opens
    /// unless the app became unavailable, whose screen a sheet would cover.
    /// The decision is `updateNoticeWaitingTapAction` in MaxKit.
    func openApprovalsIfTapWaits() {
        switch updateNoticeWaitingTapAction(
            opensApprovalsAfterAttempt: opensApprovalsAfterAttempt,
            isAttemptInFlight: isAttemptInFlight,
            connection: updateNoticeTapConnection
        ) {
        case .consumeAndOpenApprovals:
            opensApprovalsAfterAttempt = false
            presentProfile(segment: .approvals)
        case .consumeOnly:
            opensApprovalsAfterAttempt = false
        case .wait:
            break
        }
    }
}
