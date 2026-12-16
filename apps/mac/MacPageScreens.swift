import MaxKit
import SwiftUI

/// The content pages inside the Mac page frame
/// (`docs/mac-design.md` steps 5 and 6). The shared MaxKit screens keep their
/// sessions, rows and sheets; these wrappers supply the frame's title
/// and ellipsis actions, and Schedules keeps its create plus in the
/// title row, the same control as the iPhone (task 596).

/// The Goals page: the frame's ellipsis holds Refresh; creating stays
/// the category rows at the foot of the list, as on the iPhone.
struct MacGoalsPage: View {
    @Bindable private var session: GoalsSession
    private let onCompose: (String) -> Void

    init(session: GoalsSession, onCompose: @escaping (String) -> Void) {
        self.session = session
        self.onCompose = onCompose
    }

    var body: some View {
        MacPageFrame(title: "Goals", identifier: "goals-page") {
            Button("Refresh") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
            .accessibilityIdentifier("goals-page-refresh")
        } content: {
            GoalsScreen(framedSession: session, onCompose: onCompose)
        }
    }
}

/// The Schedules page: the plus circle beside the ellipsis opens the
/// create sheet the screen owns, through the binding the framed variant
/// takes; the ellipsis holds Refresh.
struct MacSchedulesPage: View {
    @Bindable private var session: SchedulesSession
    private let onOpenConversation: (String) -> Void
    @State private var isCreating = false

    init(session: SchedulesSession, onOpenConversation: @escaping (String) -> Void) {
        self.session = session
        self.onOpenConversation = onOpenConversation
    }

    var body: some View {
        MacPageFrame(title: "Schedules", identifier: "schedules-page") {
            createButton
        } menu: {
            Button("Refresh") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
            .accessibilityIdentifier("schedules-page-refresh")
        } content: {
            SchedulesScreen(
                framedSession: session,
                onOpenConversation: onOpenConversation,
                createPresented: $isCreating
            )
        }
    }

    /// The one way to add a schedule, in the title row (task 596).
    private var createButton: some View {
        Button {
            isCreating = true
        } label: {
            MaxIcon.plus.view(size: 20)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: 32, height: 32)
                .background(MaxTheme.ColorToken.surfaceMuted.color, in: Circle())
                .frame(
                    width: MaxTheme.Spacing.minTouchTarget,
                    height: MaxTheme.Spacing.minTouchTarget
                )
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("Create a schedule"))
        .accessibilityIdentifier("schedules-create")
    }
}

/// The Feed, Ideas and Activity pages inside the Mac page frame
/// (`docs/mac-design.md` step 6). The screens keep their sessions,
/// rows and sheets; these wrappers supply the frame's title and
/// ellipsis actions, and Ideas keeps its generate action as the
/// filled pill beside the title.

/// The Feed page: the ellipsis holds Refresh, the page's one action
/// while the engine has no feed prompt to edit or generate from.
struct MacFeedPage: View {
    @Bindable private var session: FeedSession
    private let onOpenConversation: (String, String?) -> Void
    private let onOpenSchedules: () -> Void

    init(
        session: FeedSession,
        onOpenConversation: @escaping (String, String?) -> Void,
        onOpenSchedules: @escaping () -> Void
    ) {
        self.session = session
        self.onOpenConversation = onOpenConversation
        self.onOpenSchedules = onOpenSchedules
    }

    var body: some View {
        MacPageFrame(title: "Feed", identifier: "feed-page") {
            Button("Refresh") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
            .accessibilityIdentifier("feed-page-refresh")
        } content: {
            MacFeedScreen(
                session: session,
                onOpenConversation: onOpenConversation,
                onOpenSchedules: onOpenSchedules
            )
        }
    }
}

/// The Ideas page: "New ideas" generates a batch, so it stays a
/// filled pill beside the title where the toolbar button was; the
/// ellipsis holds Refresh, which only reloads the open list.
struct MacIdeasPage: View {
    @Bindable private var session: IdeasSession
    private let onCompose: (String) -> Void
    private let onStart: (String) -> Void

    init(
        session: IdeasSession,
        onCompose: @escaping (String) -> Void,
        onStart: @escaping (String) -> Void
    ) {
        self.session = session
        self.onCompose = onCompose
        self.onStart = onStart
    }

    var body: some View {
        MacPageFrame(title: "Ideas", identifier: "ideas-page") {
            newIdeasButton
        } menu: {
            Button("Refresh") {
                Task { await session.load() }
            }
            .disabled(session.isLoading || session.isRefreshing)
            .accessibilityIdentifier("ideas-page-refresh")
        } content: {
            MacIdeasScreen(session: session, onCompose: onCompose, onStart: onStart)
        }
    }

    /// The generate action, in the title row: asking Max for a new
    /// batch, with a spinner in place of its glyph while one is
    /// being made, as the iPhone's button shows it (task 662);
    /// disabled while a batch is being made or the list loaded.
    private var newIdeasButton: some View {
        Button {
            Task { await session.refresh() }
        } label: {
            HStack(spacing: 6) {
                ZStack {
                    MaxIcon.refresh.view(size: 14)
                        .opacity(session.isRefreshing ? 0 : 1)
                    if session.isRefreshing {
                        ProgressView().controlSize(.mini)
                    }
                }
                .accessibilityHidden(true)
                Text("New ideas")
            }
        }
        .buttonStyle(MacPrimaryButtonStyle())
        .help("Ask Max for new ideas")
        .accessibilityIdentifier("ideas-new")
        .disabled(session.isRefreshing || session.isLoading)
    }
}

/// The Activity page: the full timeline in the frame, the ellipsis
/// holding the Refresh the toolbar button carried before.
struct MacActivityPage: View {
    @Bindable private var session: ActivitySession
    private let onOpenApproval: (String) -> Void
    private let onOpenConversation: (String) -> Void

    init(
        session: ActivitySession,
        onOpenApproval: @escaping (String) -> Void,
        onOpenConversation: @escaping (String) -> Void
    ) {
        self.session = session
        self.onOpenApproval = onOpenApproval
        self.onOpenConversation = onOpenConversation
    }

    var body: some View {
        MacPageFrame(title: "Activity", identifier: "activity-page") {
            Button("Refresh") {
                Task { await session.load() }
            }
            .disabled(session.isLoading)
            .accessibilityIdentifier("activity-page-refresh")
        } content: {
            ActivityScreen(
                framedSession: session,
                onOpenApproval: onOpenApproval,
                onOpenConversation: onOpenConversation
            )
        }
    }
}
