import Foundation
import MaxKit

/// Static sample content for the iOS screens.
///
/// The screens read this so the layout can be reviewed before the API client exists.
/// Nothing here touches the network or the engine models.
enum SampleData {

    struct Goal: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let subtitle: String
        let isDone: Bool
    }

    struct Category: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let icon: MaxIcon
    }

    struct FeedItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let subtitle: String
        let icon: MaxIcon
    }

    struct FeedSection: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let items: [FeedItem]
    }

    struct FileItem: Identifiable, Sendable {
        let id = UUID()
        let name: String
        let kind: String
    }

    struct DrawerItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let icon: MaxIcon
    }

    struct ActivityItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let detail: String
        let time: String
        let icon: MaxIcon
    }

    struct ApprovalItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let asked: String
    }

    struct ScheduleItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let when: String
        let isOneOff: Bool
    }

    struct ProfileCard: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let summary: String
        let updated: String
        let icon: MaxIcon
    }

    // MARK: - Goals

    static let tracking: [Goal] = [
        Goal(title: "Answer the owner's morning summary", subtitle: "Every day 10:16", isDone: true),
        Goal(title: "Keep the inbox under 20 unread", subtitle: "Checking every hour", isDone: false),
        Goal(title: "Watch the Acme dashboard", subtitle: "Last checked 08:02", isDone: false),
    ]

    static let goals: [Goal] = [
        Goal(title: "Ship the chat screen", subtitle: "3 of 5 steps done", isDone: false),
        Goal(title: "Learn the owner's writing style", subtitle: "From 42 messages", isDone: false),
        Goal(title: "Set up the weekly review", subtitle: "Fridays at 17:00", isDone: true),
    ]

    static let goalCategories: [Category] = [
        Category(title: "Health", icon: .heart),
        Category(title: "People", icon: .users),
        Category(title: "Money", icon: .dollarSign),
        Category(title: "Work", icon: .building),
        Category(title: "Creative", icon: .palette),
        Category(title: "Learning", icon: .laptop),
        Category(title: "Habits", icon: .circleDot),
    ]

    // MARK: - Feed

    static let feedSections: [FeedSection] = [
        FeedSection(
            title: "For you",
            items: [
                FeedItem(
                    title: "A quieter way to keep a daily log",
                    subtitle: "Max can write the day's notes from your messages, then ask you one question before saving them.",
                    icon: .ideas
                ),
                FeedItem(
                    title: "Reading a long thread in one pass",
                    subtitle: "Ask for the decisions, the open questions and the people who own them. Max keeps the answer short.",
                    icon: .chat
                ),
            ]
        ),
        FeedSection(
            title: "Following",
            items: [
                FeedItem(
                    title: "What a good schedule looks like",
                    subtitle: "A schedule that runs at a fixed time needs a fixed result. Max asks for both before it saves one.",
                    icon: .goals
                ),
                FeedItem(
                    title: "Approvals before actions",
                    subtitle: "Paying, sending and deleting pause for your yes. Everything else runs, and Max says what it did.",
                    icon: .library
                ),
            ]
        ),
    ]

    // MARK: - Ideas

    static let ideaSections: [FeedSection] = [
        FeedSection(
            title: "Try this week",
            items: [
                FeedItem(
                    title: "Let Max sort the receipts folder",
                    subtitle: "Max reads each file, names it by vendor and month, and leaves the ones it cannot place for you.",
                    icon: .fileText
                ),
                FeedItem(
                    title: "A Friday note to yourself",
                    subtitle: "Every Friday at 17:00 Max lists what got done, what slipped and what is next.",
                    icon: .alarmClock
                ),
            ]
        ),
    ]

    // MARK: - Library

    static let files: [FileItem] = [
        FileItem(name: "Acme invoice, November", kind: "PDF · 240 KB"),
        FileItem(name: "Weekly review", kind: "Markdown · 6 KB"),
        FileItem(name: "Trip to Lisbon", kind: "Folder"),
        FileItem(name: "Voice note, Monday", kind: "Audio · 1:12"),
    ]

    static let media: [FileItem] = [
        FileItem(name: "Dashboard screenshot", kind: "Image · 1280 × 800"),
        FileItem(name: "Kitchen plan", kind: "Image · 2048 × 1536"),
    ]

    // MARK: - Profile

    static let activity: [ActivityItem] = [
        ActivityItem(title: "Answered the morning summary", detail: "3 emails, 1 meeting", time: "10:16", icon: .chat),
        ActivityItem(title: "Checked the Acme dashboard", detail: "No change since 08:02", time: "09:40", icon: .globe),
        ActivityItem(title: "Saved the invoice PDF", detail: "Acme, November", time: "09:12", icon: .fileText),
    ]

    static let approvals: [ApprovalItem] = [
        ApprovalItem(title: "Send the invoice to Acme", asked: "Asked 4 minutes ago"),
        ApprovalItem(title: "Delete 12 old notes", asked: "Asked yesterday"),
    ]

    static let schedules: [ScheduleItem] = [
        ScheduleItem(title: "Morning summary", when: "Every day 10:16", isOneOff: false),
        ScheduleItem(title: "Weekly review", when: "Fridays 17:00", isOneOff: false),
        ScheduleItem(title: "City hall appointment", when: "Tomorrow 14:30", isOneOff: true),
    ]

    static let soulAndMemory: [ProfileCard] = [
        ProfileCard(title: "Soul", summary: "Who Max is for the owner", updated: "Updated 12 Nov", icon: .heart),
        ProfileCard(title: "Memory", summary: "Facts Max keeps between chats", updated: "Updated 2 Dec", icon: .chat),
    ]

    // MARK: - Drawer

    static let channels: [DrawerItem] = [
        DrawerItem(title: "Inbox", icon: .chat),
        DrawerItem(title: "Desktop", icon: .monitor),
        DrawerItem(title: "Browser", icon: .globe),
    ]

    static let sideChats: [DrawerItem] = [
        DrawerItem(title: "Invoices", icon: .fileText),
        DrawerItem(title: "Trip planning", icon: .palette),
    ]
}
