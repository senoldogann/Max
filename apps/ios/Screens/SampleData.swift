import Foundation
import MaxKit

/// Static sample content for the iOS screens that have no real data yet:
/// Feed, Ideas, Library, the drawer, and the profile segments other than
/// Activity and Schedules. Nothing here touches the network or the engine models.
enum SampleData {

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

    struct ApprovalItem: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let asked: String
    }

    struct ProfileCard: Identifiable, Sendable {
        let id = UUID()
        let title: String
        let summary: String
        let updated: String
        let icon: MaxIcon
    }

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

    static let approvals: [ApprovalItem] = [
        ApprovalItem(title: "Send the invoice to Acme", asked: "Asked 4 minutes ago"),
        ApprovalItem(title: "Delete 12 old notes", asked: "Asked yesterday"),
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
