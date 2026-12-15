import Foundation
import LocalAuthentication
import Security

/// What one key load or signature error means: the failure to show,
/// and whether the stored blob is dead and must be deleted. The blob
/// is deleted only when the key itself is gone: invalidated by a
/// biometric change, or the item is not found. Every other error (a
/// stale context, a locked device, a transient refusal) keeps it.
public struct DeviceProofKeyErrorOutcome: Equatable, Sendable {
    public let failure: DeviceProofFailure
    public let deletesKey: Bool

    public init(failure: DeviceProofFailure, deletesKey: Bool) {
        self.failure = failure
        self.deletesKey = deletesKey
    }
}

/// The outcome one load or signing error means, by its error domain and
/// code. Both branches map through here, so a signature-time
/// invalidation deletes the dead blob exactly as a load-time one does
/// and the next attempt shows the detect, delete, re-pair path.
///
/// `errSecAuthFailed` after a successful biometric evaluation means the
/// key's `.biometryCurrentSet` access control no longer matches the
/// enrolled set: the key is invalidated and can never sign again.
public func deviceProofKeyErrorOutcome(
    domain: String, code: Int
) -> DeviceProofKeyErrorOutcome {
    if domain == LAErrorDomain, let laCode = LAError.Code(rawValue: code) {
        return DeviceProofKeyErrorOutcome(
            failure: deviceProofFailure(for: laCode), deletesKey: false
        )
    }
    guard domain == NSOSStatusErrorDomain || domain == "com.apple.security" else {
        return DeviceProofKeyErrorOutcome(failure: .notAvailable, deletesKey: false)
    }
    switch OSStatus(code) {
    case errSecItemNotFound:
        return DeviceProofKeyErrorOutcome(failure: .unenrolled, deletesKey: true)
    case errSecAuthFailed:
        return DeviceProofKeyErrorOutcome(failure: .biometricChanged, deletesKey: true)
    case errSecInteractionNotAllowed:
        return DeviceProofKeyErrorOutcome(failure: .deviceLocked, deletesKey: false)
    case errSecUserCanceled:
        return DeviceProofKeyErrorOutcome(failure: .cancelled, deletesKey: false)
    default:
        return DeviceProofKeyErrorOutcome(failure: .notAvailable, deletesKey: false)
    }
}

/// The outcome one thrown load or signing error means, unwrapping the
/// Security framework error behind Secure Enclave failures.
func deviceProofKeyErrorOutcome(for error: Error) -> DeviceProofKeyErrorOutcome {
    if let laError = error as? LAError {
        return DeviceProofKeyErrorOutcome(
            failure: deviceProofFailure(for: laError.code), deletesKey: false
        )
    }
    // Secure Enclave key operations throw the Security framework's CFError,
    // which bridges to NSError (NSOSStatusErrorDomain with the OSStatus).
    let nsError = error as NSError
    return deviceProofKeyErrorOutcome(domain: nsError.domain, code: nsError.code)
}
