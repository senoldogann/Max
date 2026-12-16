import MaxKit
import SwiftUI

/// The Goals and Schedules pages inside the Mac page frame
/// (`docs/mac-design.md` step 5). The shared MaxKit screens keep their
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
        .buttonStyle(.maxPlain)
        .accessibilityLabel(Text("Create a schedule"))
        .accessibilityIdentifier("schedules-create")
    }
}
