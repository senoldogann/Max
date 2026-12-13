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

    /// Whether a connect or reconnect is running: the first connect of
    /// this root, or one the reconnect gate let through.
    var isAttemptInFlight: Bool {
        isFirstConnectRunning || reconnectGate.isConnecting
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
            guard reconnectGate.request(.engineBack) else { return }
            Task { await runReconnects(from: .engineBack) }
        case .openWhenAttemptEnds:
            opensApprovalsAfterAttempt = true
        case .nothing:
            break
        }
    }

    /// Asks the engine for its version with the client the app already
    /// has, keeping every session: a mismatch makes the app unavailable as
    /// the connect path does, anything else opens Approvals. A connect or
    /// reconnect that replaced the client while the check ran decides
    /// instead, as if the tap had come during it.
    private func checkVersionThenOpenApprovals(client: MaxClient) async {
        let server: Result<VersionOut, any Error>
        do {
            server = .success(try await client.serverInfo())
        } catch {
            server = .failure(error)
        }
        guard case .connected(let current, _) = connection, current === client else {
            opensApprovalsAfterAttempt = true
            openApprovalsIfTapWaits()
            return
        }
        switch updateNoticeVersionVerdict(server: server, client: .current) {
        case .openApprovals:
            profileSheetSegment = .approvals
        case .updateNeeded(let side):
            becomeUnavailable(
                reason: IOSConnection.updateReason(side: side),
                transition: .unavailableUpdateNeeded(side)
            )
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
    func openApprovalsIfTapWaits() {
        guard opensApprovalsAfterAttempt, !isAttemptInFlight else { return }
        opensApprovalsAfterAttempt = false
        if opensApprovalsAfterUpdateNoticeTap(connection: updateNoticeTapConnection) {
            profileSheetSegment = .approvals
        }
    }
}
