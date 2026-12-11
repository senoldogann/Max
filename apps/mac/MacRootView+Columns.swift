import MaxKit
import SwiftUI

/// The detail columns for the destinations beside the chat, split out
/// of `MacRootView.swift` so each file stays under the size rule.
extension MacRootView {

    /// The schedules screen, or a short wait while its session is made.
    ///
    /// The design lists Schedules among the inspector segments; it is a
    /// sidebar destination for now, because its rows and create sheet need
    /// more width than the chat inspector gives.
    @ViewBuilder
    var schedulesColumn: some View {
        if let schedulesSession {
            SchedulesScreen(session: schedulesSession)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The activity screen, or a short wait while its session is made.
    @ViewBuilder
    var activityColumn: some View {
        if let activitySession {
            ActivityScreen(
                session: activitySession,
                onOpenApproval: openApprovalFromActivity,
                onOpenConversation: openSideChat
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The feed screen, or a short wait while its session is made.
    @ViewBuilder
    var feedColumn: some View {
        if let feedSession {
            MacFeedScreen(session: feedSession, onOpenConversation: openSideChat)
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The ideas screen, or a short wait while its session is made.
    @ViewBuilder
    var ideasColumn: some View {
        if let ideasSession {
            MacIdeasScreen(
                session: ideasSession,
                onOpenConversation: openSideChat,
                onOpenSchedules: { selection = .schedules }
            )
        } else {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}
