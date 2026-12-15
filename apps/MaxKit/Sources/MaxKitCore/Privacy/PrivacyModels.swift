import Foundation

/// What Max keeps on this Mac, as the engine counts it (`GET /v1/privacy`).
/// The privacy screen shows these numbers next to the words that say what
/// they are; the engine never sends a sentence.
public struct PrivacySummary: Decodable, Equatable, Sendable {
    public let conversations: Int
    public let messages: Int
    public let goals: Int
    public let schedules: Int
    public let pairedDevices: Int
    public let memoryBytes: Int

    public init(
        conversations: Int,
        messages: Int,
        goals: Int,
        schedules: Int,
        pairedDevices: Int,
        memoryBytes: Int
    ) {
        self.conversations = conversations
        self.messages = messages
        self.goals = goals
        self.schedules = schedules
        self.pairedDevices = pairedDevices
        self.memoryBytes = memoryBytes
    }

    enum CodingKeys: String, CodingKey {
        case conversations
        case messages
        case goals
        case schedules
        case pairedDevices = "paired_devices"
        case memoryBytes = "memory_bytes"
    }
}

/// What one erase removed (`POST /v1/privacy/erase`). `failedPaths` names
/// the files Max could not delete, so the screen can say so instead of
/// claiming a clean erase.
public struct EraseReport: Decodable, Equatable, Sendable {
    public let erased: Bool
    public let removedRows: Int
    public let removedPaths: Int
    public let unpairedDevices: Int
    public let failedPaths: [String]

    public init(
        erased: Bool,
        removedRows: Int,
        removedPaths: Int,
        unpairedDevices: Int,
        failedPaths: [String]
    ) {
        self.erased = erased
        self.removedRows = removedRows
        self.removedPaths = removedPaths
        self.unpairedDevices = unpairedDevices
        self.failedPaths = failedPaths
    }

    enum CodingKeys: String, CodingKey {
        case erased
        case removedRows = "removed_rows"
        case removedPaths = "removed_paths"
        case unpairedDevices = "unpaired_devices"
        case failedPaths = "failed_paths"
    }
}

/// Which surface the privacy screen is on. The erase is confirmed with a
/// typed word everywhere, and with a Face ID or Touch ID prompt on top
/// when the caller is a paired device.
public enum PrivacySurface: Sendable {
    case phone
    case mac
}
