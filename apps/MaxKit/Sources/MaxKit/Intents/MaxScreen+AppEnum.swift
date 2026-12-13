import AppIntents

/// The screens an intent offers, as the Shortcuts app lists them.
extension MaxScreen: AppEnum {
    public static var typeDisplayRepresentation: TypeDisplayRepresentation {
        TypeDisplayRepresentation(name: localized("Screen"))
    }

    public static var caseDisplayRepresentations: [MaxScreen: DisplayRepresentation] {
        [
            .chat: DisplayRepresentation(title: localized("Chat")),
            .activity: DisplayRepresentation(title: localized("Activity")),
            .feed: DisplayRepresentation(title: localized("Feed")),
            .ideas: DisplayRepresentation(title: localized("Ideas")),
            .goals: DisplayRepresentation(title: localized("Goals")),
            .schedules: DisplayRepresentation(title: localized("Schedules")),
        ]
    }
}
