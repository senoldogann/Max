import AppIntents

/// The screens an intent offers, as the Shortcuts app lists them.
extension MaxScreen: AppEnum {
    public static var typeDisplayRepresentation: TypeDisplayRepresentation {
        TypeDisplayRepresentation(name: LocalizedStringResource("Screen", bundle: .module))
    }

    public static var caseDisplayRepresentations: [MaxScreen: DisplayRepresentation] {
        [
            .chat: DisplayRepresentation(title: LocalizedStringResource("Chat", bundle: .module)),
            .activity: DisplayRepresentation(title: LocalizedStringResource("Activity", bundle: .module)),
            .feed: DisplayRepresentation(title: LocalizedStringResource("Feed", bundle: .module)),
            .ideas: DisplayRepresentation(title: LocalizedStringResource("Ideas", bundle: .module)),
            .goals: DisplayRepresentation(title: LocalizedStringResource("Goals", bundle: .module)),
            .schedules: DisplayRepresentation(title: LocalizedStringResource("Schedules", bundle: .module)),
        ]
    }
}
