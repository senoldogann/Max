import Foundation

/// What asking for the profile sheet on a segment does, given the
/// sheets the root already has up (task 433, M98).
public enum ProfileSheetPresentation<Segment: Equatable>: Equatable {
    /// No sheet is up: present the profile on the segment now.
    case present(Segment)
    /// The profile is already up on another segment: switch it to
    /// the requested one in place. The root tracks the segment the
    /// sheet actually shows, manual changes included, so this is
    /// also the answer for a push naming the segment the sheet
    /// opened on after the owner moved away from it by hand;
    /// without the tracking that push rewrote the presented item
    /// with the value it already held and landed nowhere
    /// (task 433, slice 3).
    case switchSegment(Segment)
    /// The profile is already up on the requested segment: leave it.
    case alreadyShowing
    /// Settings is up: dismiss it and present the profile once it is
    /// gone. Dismissing one sheet and presenting another in the same
    /// update drops the presentation.
    case presentAfterSettingsDismisses(Segment)
}

/// The presentation decision for one profile request: a push tap, a
/// deep link, the update notice or the avatar. `presentedSegment`
/// is the segment the sheet actually shows, not the one it opened
/// on: the root owns it and the sheet writes manual changes back.
public func profileSheetPresentation<Segment: Equatable>(
    requested: Segment,
    presentedSegment: Segment?,
    isSettingsPresented: Bool
) -> ProfileSheetPresentation<Segment> {
    if let presentedSegment {
        return presentedSegment == requested ? .alreadyShowing : .switchSegment(requested)
    }
    if isSettingsPresented {
        return .presentAfterSettingsDismisses(requested)
    }
    return .present(requested)
}

/// The item the profile sheet is presented with. Its identity is one
/// constant, whatever segment it shows: `sheet(item:)` dismisses and
/// presents again whenever the item's id changes, so keying it on the
/// segment made every tab switch drop the whole sheet and open it anew.
public struct ProfileSheetItem<Segment: Equatable>: Identifiable, Equatable {
    public let segment: Segment

    public init(segment: Segment) {
        self.segment = segment
    }

    public var id: String { "profile-sheet" }
}
