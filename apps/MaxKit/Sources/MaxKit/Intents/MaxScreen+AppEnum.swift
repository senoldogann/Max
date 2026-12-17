import AppIntents

/// The screens an intent offers, as the Shortcuts app lists them.
extension MaxScreen: AppEnum {
    public static var typeDisplayRepresentation: TypeDisplayRepresentation {
        TypeDisplayRepresentation(name: LocalizedStringResource("Screen", table: "Intents", bundle: .module))
    }

    public static var caseDisplayRepresentations: [MaxScreen: DisplayRepresentation] {
        [
            .chat: DisplayRepresentation(title: LocalizedStringResource("Chat", table: "Shared", bundle: .module)),
            .activity: DisplayRepresentation(title: LocalizedStringResource("Activity", table: "Shared", bundle: .module)),
            .feed: DisplayRepresentation(title: LocalizedStringResource("Feed", table: "Intents", bundle: .module)),
            .ideas: DisplayRepresentation(title: LocalizedStringResource("Ideas", table: "Intents", bundle: .module)),
            .goals: DisplayRepresentation(title: LocalizedStringResource("Goals", table: "Shared", bundle: .module)),
            .schedules: DisplayRepresentation(title: LocalizedStringResource("Schedules", table: "Shared", bundle: .module)),
            .approvals: DisplayRepresentation(title: LocalizedStringResource("Approvals", table: "Navigation", bundle: .module)),
        ]
    }
}
