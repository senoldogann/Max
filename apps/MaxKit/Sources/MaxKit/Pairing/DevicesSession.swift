import Foundation
import Observation

/// The devices list and the pairing code behind Settings → Devices.
///
/// A thin adapter: the rows and the code arrive from `MaxClient`, the row
/// words are the pure `deviceRowPresentation`, and the screen reads plain
/// state. Confirming a pending pairing is not here: the app asks the owner
/// wherever they are, not only while Settings is open.
@MainActor
@Observable
public final class DevicesSession {
    /// Every device that can use Max, in the order maxd returned them.
    public private(set) var devices: [Device] = []
    /// True while the device list is being fetched.
    public private(set) var isLoading = false
    /// Why the last fetch, rename or revoke failed, or nil.
    public private(set) var errorText: String?
    /// True once a fetch has finished, so the screen can tell an empty
    /// list from an unloaded one.
    public private(set) var hasLoaded = false
    /// The pairing code the sheet is showing, or nil before the first one.
    public private(set) var pairingCode: PairingCode?
    /// True while a new pairing code is on its way from maxd.
    public private(set) var isCreatingCode = false
    /// A failed code request belongs to the sheet, not the devices list.
    public private(set) var pairingCodeError: String?
    @ObservationIgnored private var codeGeneration = 0
    @ObservationIgnored private var codeRequest: (generation: Int, task: Task<PairingCode, Error>)?

    /// The devices whose revoke is on its way to maxd, so their buttons rest.
    public private(set) var revokingIDs: Set<Int> = []

    private let client: MaxClient
    /// Counts the loads asked for, oldest first.
    @ObservationIgnored private var loadGeneration = 0
    /// The load whose answer the list shows, or 0 before any.
    @ObservationIgnored private var appliedGeneration = 0
    /// The load whose failure `errorText` shows, or 0.
    @ObservationIgnored private var failedGeneration = 0
    /// The loads still waiting for maxd, so `isLoading` covers them all.
    @ObservationIgnored private var loadsInFlight = 0
    /// The failure of an older load kept while a newer load was on its way,
    /// shown only when every load ended with no list and no failure of its
    /// own (an older load failed, the newer one was cancelled).
    @ObservationIgnored private var keptFailure: (generation: Int, message: String)?

    public init(client: MaxClient) {
        self.client = client
    }

    /// Fetches the device list. A failure keeps the rows already shown and
    /// sets `errorText`. A load cancelled because its view went away (the
    /// pairing sheet's reload loop) is not a failure and leaves no message.
    ///
    /// Loads may overlap, and every one runs: the pairing sheet's Done
    /// reloads while the sheet's own reload, started before the owner
    /// allowed the phone, may still be on its way or being cancelled.
    /// Dropping the newer load left the new phone off the list (Mac UI test
    /// `testPairAndRevokeDevice`, CI run 48966734928). An answer is shown
    /// unless a newer answer already is; a failure is shown when it is the
    /// newest load's and no newer answer was shown, and only a newer answer
    /// clears it. An older load's failure that raced a newer one is kept and
    /// shown when the newer load is cancelled and nothing is on screen.
    /// A failed revoke or rename is tied to the loads asked for up to its own
    /// reload, so a load that started before it cannot clear its message.
    public func load() async {
        loadGeneration += 1
        let generation = loadGeneration
        loadsInFlight += 1
        isLoading = true
        defer {
            loadsInFlight -= 1
            isLoading = loadsInFlight > 0
            if !isLoading {
                showKeptFailure()
            }
        }
        do {
            let fetched = try await client.devices()
            if generation > appliedGeneration {
                appliedGeneration = generation
                devices = fetched
                hasLoaded = true
            }
            if let kept = keptFailure, generation > kept.generation {
                keptFailure = nil
            }
            if generation > failedGeneration {
                errorText = nil
            }
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            guard generation > appliedGeneration else { return }
            let message = ownerFacingErrorText(for: error)
            if generation == loadGeneration {
                failedGeneration = generation
                keptFailure = nil
                errorText = message
            } else if keptFailure == nil || generation > keptFailure!.generation {
                keptFailure = (generation, message)
            }
        }
    }

    /// Shows the failure of an older load when no newer load is left and
    /// nothing is on screen: an older load failed, the newer one was
    /// cancelled, and the screen would otherwise show a spinner for ever.
    private func showKeptFailure() {
        guard !hasLoaded, errorText == nil, let kept = keptFailure else { return }
        failedGeneration = kept.generation
        keptFailure = nil
        errorText = kept.message
    }

    /// Shows a failed revoke or rename over the list's error. The failure is
    /// tied to the loads asked for up to `generation`, so a load that started
    /// before the action cannot clear its message; a later load can.
    private func showActionFailure(_ message: String, through generation: Int) {
        keptFailure = nil
        failedGeneration = max(failedGeneration, generation)
        errorText = message
    }

    /// Withdraws the previous receipt immediately. Let a request already
    /// sent finish before a reopened sheet can replace it.
    public func endPairingSheet() {
        codeGeneration += 1
        pairingCode = nil
        pairingCodeError = nil
        isCreatingCode = false
    }

    /// The server may have replaced the old code even if its answer is lost.
    public func createPairingCode() async {
        guard !isCreatingCode, !Task.isCancelled else { return }
        let generation = codeGeneration
        pairingCode = nil
        pairingCodeError = nil
        isCreatingCode = true
        let predecessor = codeRequest?.task
        let client = self.client
        let request = Task {
            if let predecessor { _ = await predecessor.result }
            guard codeGeneration == generation else { throw CancellationError() }
            return try await client.createPairing()
        }
        codeRequest = (generation, request)
        let outcome = await request.result
        if codeRequest?.generation == generation { codeRequest = nil }
        guard generation == codeGeneration else { return }
        isCreatingCode = false
        guard !Task.isCancelled else { return }
        switch outcome {
        case .success(let code):
            pairingCode = code
        case .failure(let error):
            guard !(error is CancellationError), (error as? URLError)?.code != .cancelled else { return }
            pairingCodeError = ownerFacingErrorText(for: error)
        }
    }

    /// Revokes one paired device, then reloads so its row goes. A failure
    /// reloads too, because maxd may have settled it another way, and keeps
    /// maxd's own message on screen.
    public func revoke(id: Int) async {
        guard devices.contains(where: { $0.id == id && $0.kind == .paired }),
            !revokingIDs.contains(id)
        else {
            return
        }
        revokingIDs.insert(id)
        var failure: String?
        do {
            try await client.revokeDevice(id: id)
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        revokingIDs.remove(id)
        let loadsBefore = loadGeneration
        await load()
        if let failure {
            showActionFailure(failure, through: loadsBefore + 1)
        }
    }

    /// Renames one device in maxd, then reloads so its row shows the new
    /// name. A failure keeps maxd's own message on screen.
    public func rename(id: Int, name: String) async {
        guard let name = deviceRenameName(name) else { return }
        var failure: String?
        do {
            try await client.renameDevice(id: id, name: name)
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        let loadsBefore = loadGeneration
        await load()
        if let failure {
            showActionFailure(failure, through: loadsBefore + 1)
        }
    }
}
