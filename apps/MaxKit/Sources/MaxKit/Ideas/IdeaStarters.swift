import Foundation

/// One fixed prompt the owner can start in a new chat. The prompt is resolved
/// from MaxKit's catalog, so the composer receives the app's own language.
public struct IdeaStarter: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let prompt: String

    public init(id: String, title: String, prompt: String) {
        self.id = id
        self.title = title
        self.prompt = prompt
    }
}

/// A category of fixed starters, shown after the engine's personal ideas.
public struct IdeaStarterCategory: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let icon: MaxIcon
    public let starters: [IdeaStarter]

    public init(id: String, title: String, icon: MaxIcon, starters: [IdeaStarter]) {
        self.id = id
        self.title = title
        self.icon = icon
        self.starters = starters
    }
}

/// The fixed starter catalog, in screen order. This is data, not view layout:
/// both apps read the same categories, titles and prompts from this one list.
public enum IdeaStarterCatalog {
    public static let categories: [IdeaStarterCategory] = [
        IdeaStarterCategory(
            id: "productivity",
            title: String(localized: "Productivity", table: "Goals", bundle: .module),
            icon: .laptop,
            starters: [
                IdeaStarter(
                    id: "morning-brief",
                    title: String(localized: "Morning brief", table: "Ideas", bundle: .module),
                    prompt: String(
                        localized: "Give me a morning brief with my deadlines, the weather, and my goals for today.", table: "Ideas",
                        bundle: .module
                    )
                ),
                IdeaStarter(
                    id: "weekly-goal-review",
                    title: String(localized: "Weekly goal review", table: "Ideas", bundle: .module),
                    prompt: String(
                        localized: "Review my goals for this week. Summarize my progress, what’s left, and what I should focus on next.", table: "Ideas",
                        bundle: .module
                    )
                ),
            ]
        ),
        IdeaStarterCategory(
            id: "shopping",
            title: String(localized: "Shopping", table: "Ideas", bundle: .module),
            icon: .dollarSign,
            starters: [
                IdeaStarter(
                    id: "price-watch",
                    title: String(localized: "Price watch", table: "Ideas", bundle: .module),
                    prompt: String(
                        localized: "Check the price of the product on this page: [paste a product page link]. Find its current price and any available price history, then tell me whether it looks like a good deal.", table: "Ideas",
                        bundle: .module
                    )
                ),
            ]
        ),
        IdeaStarterCategory(
            id: "health-fitness",
            title: String(localized: "Health and Fitness", table: "Ideas", bundle: .module),
            icon: .heart,
            starters: [
                IdeaStarter(
                    id: "weekly-activity-check-in",
                    title: String(localized: "Weekly activity check-in", table: "Ideas", bundle: .module),
                    prompt: String(
                        localized: "Help me check in on my activity this week. Ask what movement or exercise I did, summarize the pattern, and suggest one realistic goal for next week.", table: "Ideas",
                        bundle: .module
                    )
                ),
            ]
        ),
        IdeaStarterCategory(
            id: "home",
            title: String(localized: "Home", table: "Ideas", bundle: .module),
            icon: .building,
            starters: [
                IdeaStarter(
                    id: "import-ai-memory",
                    title: String(localized: "Import what another AI knows about me", table: "Ideas", bundle: .module),
                    prompt: String(
                        localized: "Ask me to paste an export of what another AI knows about me. Read the export and save the useful, lasting facts to memory with your memory tool. Tell me what you saved.", table: "Ideas",
                        bundle: .module
                    )
                ),
            ]
        ),
    ]
}
