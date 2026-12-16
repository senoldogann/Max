import Foundation

/// What asking for the profile sheet on a segment does, given the
/// sheets the root already has up (task 433, M98).
public enum ProfileSheetPresentation<Segment: Equatable>: Equatable {
    /// No sheet is up: present the profile on the segment now.
    case present(Segment)
    /// The profile is already up: switch it to the segment in place.
    /// Rewriting the presented item alone never moved the sheet's own
    /// segment state, so a push tap landed on the old segment.
    case switchSegment(Segment)
    /// Settings is up: dismiss it and present the profile once it is
    /// gone. Dismissing one sheet and presenting another in the same
    /// update drops the presentation.
    case presentAfterSettingsDismisses(Segment)
}

/// The presentation decision for one profile request: a push tap, a
/// deep link, the update notice or the avatar.
public func profileSheetPresentation<Segment: Equatable>(
    requested: Segment,
    presentedSegment: Segment?,
    isSettingsPresented: Bool
) -> ProfileSheetPresentation<Segment> {
    if presentedSegment != nil {
        return .switchSegment(requested)
    }
    if isSettingsPresented {
        return .presentAfterSettingsDismisses(requested)
    }
    return .present(requested)
}
