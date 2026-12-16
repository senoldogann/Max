/// Stable, content-free report labels. The same segments share names on
/// both platforms, and the panel namespace tells them apart.
public enum ReportPanelSegment: String, Sendable {
    case activity
    case approvals
    case live
    case schedules
    case library
    case identity

    public enum Container: String, Sendable {
        case profile
        case inspector
    }

    public func screen(in container: Container) -> String {
        "\(container.rawValue).\(rawValue)"
    }
}

/// A presented profile's current selection is independent of the item
/// that opened the sheet. Ignore callbacks belonging to another opening.
public struct ReportProfileSelection: Equatable, Sendable {
    public let openedOn: ReportPanelSegment
    public let visible: ReportPanelSegment

    public init(openedOn: ReportPanelSegment, visible: ReportPanelSegment) {
        self.openedOn = openedOn
        self.visible = visible
    }

    public func screen(openedOn currentOpening: ReportPanelSegment?) -> String? {
        guard let currentOpening else { return nil }
        return (openedOn == currentOpening ? visible : currentOpening).screen(in: .profile)
    }
}
