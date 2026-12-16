import Foundation

/// One create the owner asked for, named by a client-chosen id (task 761).
///
/// maxd answers a create that repeats an earlier one's id with the
/// schedule that create made, so a retry after a lost response never
/// makes a second schedule, home chat or run.
public struct ScheduleCreateIntent: Equatable, Sendable {
    public let id: UUID
    public let spec: ScheduleSpec

    public init(id: UUID, spec: ScheduleSpec) {
        self.id = id
        self.spec = spec
    }
}

/// The intent for creating `spec`: the unfinished one when this is an
/// exact retry of it, a new id otherwise. A create that succeeded leaves
/// no pending intent, so creating the same schedule again on purpose
/// still makes a second one.
public func scheduleCreateIntent(
    for spec: ScheduleSpec, pending: ScheduleCreateIntent?, newID: () -> UUID = UUID.init
) -> ScheduleCreateIntent {
    if let pending, pending.spec == spec {
        return pending
    }
    return ScheduleCreateIntent(id: newID(), spec: spec)
}
