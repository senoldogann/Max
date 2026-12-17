import Foundation

/// Whether a secret-card save starts with the device proof instead of a
/// bearer-only request. A device with a local proof key must send the proof
/// in the first request: a bearer probe would always answer 403
/// `needs_device_proof`. A keyless device has nothing to sign and still
/// tries bearer first, which the keyless local device may save with.
public func secretSaveStartsWithProof(hasLocalKey: Bool) -> Bool {
    hasLocalKey
}
