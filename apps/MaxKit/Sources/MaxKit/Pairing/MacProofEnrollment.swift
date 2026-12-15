#if os(macOS)
    import CryptoKit
    import Foundation
    import OSLog

    /// The public key submitted by this authenticated local device.
    struct MacProofBinding: Sendable {
        let deviceID: Int
        let createdAt: String
        let publicKey: String
    }

    /// The Mac never prepares or repairs a proof key through a paired client.
    struct MacProofSession: Sendable {
        private static let logger = Logger(subsystem: "dev.senoldogan.max", category: "device-proof")
        typealias Signer = @Sendable (Data, String, String) async throws -> String

        private let client: MaxClient
        private let keyStore: DeviceProofKeyStore
        private let scope: [UInt8]
        private let signer: Signer

        init?(
            client: MaxClient, keyStore: DeviceProofKeyStore, signer: Signer? = nil
        ) {
            guard client.baseURL == LocalEngine.baseURL(environment: ProcessInfo.processInfo.environment)
            else { return nil }
            self.client = client
            self.keyStore = keyStore
            self.signer = signer ?? { bytes, reason, publicKey in
                try await keyStore.sign(bytes, reason: reason, expectedPublicKey: publicKey)
            }
            // Only a process-local coalescing key; never logged or persisted.
            self.scope = Array(SHA256.hash(data: Data(client.deviceToken.utf8)))
        }

        func enroll() async throws -> MacProofBinding {
            try Task.checkCancellation()
            return try await MacEnrollmentCoordinator.shared.enroll(scope: scope) {
                let current = try await localDevice()
                guard let key = keyStore.keyForEnrollment() else {
                    switch keyStore.keyPresence() {
                    case .locked: throw DeviceProofFailure.deviceLocked
                    case .present: throw DeviceProofFailure.unenrolled
                    case .absent, .unavailable: throw DeviceProofFailure.notAvailable
                    }
                }
                // A failed or lost response says nothing about whether maxd
                // stored the public key. Keep the local half for a later retry.
                if key.replaced || (key.created && current.proofKey) {
                    Self.logger.info("Recreated proof key for device \(current.id, privacy: .public)")
                }
                try await client.enrollProofKey(publicKey: key.publicKey)
                return MacProofBinding(
                    deviceID: current.id, createdAt: current.createdAt, publicKey: key.publicKey
                )
            }
        }

        func validate(_ binding: MacProofBinding) async throws {
            try Task.checkCancellation()
            let current = try await localDevice()
            guard current.id == binding.deviceID, current.createdAt == binding.createdAt, current.proofKey else {
                throw DeviceProofFailure.revoked
            }
        }

        func sign(
            _ bytes: Data, reason: String, binding: MacProofBinding
        ) async throws -> String {
            try await signer(bytes, reason, binding.publicKey)
        }

        func mayTryBearerFirst() async throws -> Bool {
            _ = try await localDevice()
            return keyStore.keyPresence() == .absent
        }

        private func localDevice() async throws -> Device {
            let current = try await client.devices().filter(\.current)
            guard current.count == 1, let device = current.first, device.kind == .local else {
                throw DeviceProofFailure.unenrolled
            }
            return device
        }
    }

    /// Serialize enrollment across tokens and share only an in-flight
    /// request for the same identity. Never cache a verified enrollment.
    actor MacEnrollmentCoordinator {
        static let shared = MacEnrollmentCoordinator()

        private struct Entry {
            let task: Task<MacProofBinding, Error>
        }

        private var entries: [[UInt8]: Entry] = [:]
        private var tail: Task<Void, Never>?

        func enroll(
            scope: [UInt8], operation: @escaping @Sendable () async throws -> MacProofBinding
        ) async throws -> MacProofBinding {
            if let existing = entries[scope] {
                let result = await existing.task.result
                try Task.checkCancellation()
                return try result.get()
            }
            let task = enqueue(operation)
            entries[scope] = Entry(task: task)
            let result = await task.result
            entries.removeValue(forKey: scope)
            try Task.checkCancellation()
            return try result.get()
        }

        func removeInvalidKey(_ operation: @escaping @Sendable () -> Void) async {
            _ = await enqueue { operation() }.result
        }

        private func enqueue<Value: Sendable>(
            _ operation: @escaping @Sendable () async throws -> Value
        ) -> Task<Value, Error> {
            let predecessor = tail
            let task = Task {
                await predecessor?.value
                return try await operation()
            }
            tail = Task { _ = await task.result }
            return task
        }
    }

    /// Launch preflight is silent; a later foreground action checks again.
    public enum MacProofEnrollment: Equatable, Sendable {
        case enrolled
        case unsupported
        case engineTooOld
        case failed
    }

    public func enrollMacProofKey(
        client: MaxClient, keyStore: DeviceProofKeyStore
    ) async -> MacProofEnrollment {
        guard let mac = MacProofSession(client: client, keyStore: keyStore) else { return .failed }
        do {
            _ = try await mac.enroll()
            return .enrolled
        } catch DeviceProofFailure.notAvailable {
            return .unsupported
        } catch MaxClientError.http(let status, _) where status == 404 {
            return .engineTooOld
        } catch {
            return .failed
        }
    }
#endif
