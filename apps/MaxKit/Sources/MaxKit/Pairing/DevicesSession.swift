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
    /// Why the last fetch, code or revoke failed, or nil.
    public private(set) var errorText: String?
    /// True once a fetch has finished, so the screen can tell an empty
    /// list from an unloaded one.
    public private(set) var hasLoaded = false
    /// The pairing code the sheet is showing, or nil before the first one.
    public private(set) var pairingCode: PairingCode?
    /// True while a new pairing code is on its way from maxd.
    public private(set) var isCreatingCode = false
    /// The devices whose revoke is on its way to maxd, so their buttons rest.
    public private(set) var revokingIDs: Set<Int> = []

    private let client: MaxClient
    /// Counts the loads asked for; only the newest one's answer is kept.
    @ObservationIgnored private var loadGeneration = 0
    /// The loads still waiting for maxd, so `isLoading` covers them all.
    @ObservationIgnored private var loadsInFlight = 0

    public init(client: MaxClient) {
        self.client = client
    }

    /// Fetches the device list. A failure keeps the rows already shown and
    /// sets `errorText`. A load cancelled because its view went away (the
    /// pairing sheet's reload loop) is not a failure and leaves no message.
    ///
    /// A load asked for while another is in flight runs too, and only the
    /// newest one's answer is kept: the pairing sheet's Done reloads while
    /// the sheet's own reload, started before the owner allowed the phone,
    /// may still be on its way or being cancelled. Dropping the newer load
    /// left the new phone off the list until Max came forward again (Mac UI
    /// test `testPairAndRevokeDevice`, CI run 48966734928).
    public func load() async {
        loadGeneration += 1
        let generation = loadGeneration
        loadsInFlight += 1
        isLoading = true
        defer {
            loadsInFlight -= 1
            isLoading = loadsInFlight > 0
        }
        do {
            let fetched = try await client.devices()
            guard generation == loadGeneration else { return }
            devices = fetched
            hasLoaded = true
            errorText = nil
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            guard generation == loadGeneration else { return }
            errorText = ownerFacingErrorText(for: error)
        }
    }

    /// Asks maxd for a fresh pairing code, replacing any earlier one. A
    /// failure keeps the code already shown, if there is one. A request
    /// cancelled because the sheet closed leaves no message.
    public func createPairingCode() async {
        guard !isCreatingCode else { return }
        isCreatingCode = true
        do {
            pairingCode = try await client.createPairing()
            errorText = nil
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            errorText = ownerFacingErrorText(for: error)
        }
        isCreatingCode = false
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
        await load()
        if let failure {
            errorText = failure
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
        await load()
        if let failure {
            errorText = failure
        }
    }
}
