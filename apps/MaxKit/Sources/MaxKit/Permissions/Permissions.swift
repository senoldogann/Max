import Foundation

public enum PermissionState: String, Decodable, Equatable, Sendable {
    case granted
    case denied
    case notAsked = "not_asked"

    public var label: String {
        switch self {
        case .granted: "Granted"
        case .denied: "Not granted"
        case .notAsked: "Not asked"
        }
    }
}

public struct Permissions: Decodable, Equatable, Sendable {
    public struct Automation: Decodable, Equatable, Sendable {
        public let bundleID: String
        public let status: PermissionState

        enum CodingKeys: String, CodingKey {
            case bundleID = "bundle_id"
            case status
        }
    }

    public let accessibility: PermissionState
    public let screenRecording: PermissionState
    public let automation: [Automation]

    enum CodingKeys: String, CodingKey {
        case accessibility, automation
        case screenRecording = "screen_recording"
    }
}

public enum PermissionPane: String, Hashable, Sendable {
    case accessibility = "Accessibility"
    case screenRecording = "Screen & System Audio Recording"
    case automation = "Automation"

    /// Local settings links. Values never come from the engine or a tool.
    public var settingsURL: URL? {
        let target: String
        switch self {
        case .accessibility: target = "Privacy_Accessibility"
        case .screenRecording: target = "Privacy_ScreenCapture"
        case .automation: target = "Privacy_Automation"
        }
        return URL(string: "x-apple.systempreferences:com.apple.preference.security?\(target)")
    }
}

public struct PermissionRow: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let status: PermissionState
    public let pane: PermissionPane
}

public func permissionRows(_ permissions: Permissions) -> [PermissionRow] {
    [
        PermissionRow(
            id: "accessibility", title: "Accessibility",
            status: permissions.accessibility, pane: .accessibility
        ),
        PermissionRow(
            id: "screen-recording", title: "Screen Recording",
            status: permissions.screenRecording, pane: .screenRecording
        ),
    ] + permissions.automation.map { item in
        PermissionRow(
            id: "automation:\(item.bundleID)", title: "Automation: \(item.bundleID)",
            status: item.status, pane: .automation
        )
    }
}
