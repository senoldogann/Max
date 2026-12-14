import AppKit
import MaxKit
import SwiftUI

/// Publishes where the owner is on the Mac, so the iPhone offers the same
/// chat or screen, and nothing else.
///
/// Only one activity is current at a time: the previous one is resigned
/// before the next becomes current, so the phone shows one offer and not a
/// stack of stale ones. Re-publishing the same place is a no-op, because a
/// new activity for the same place makes the phone's offer flicker.
@MainActor
final class MacHandoff {
    private var current: NSUserActivity?
    /// The place the current activity stands for, for the no-op check.
    private var currentKey: String?

    /// Hands the open chat over. Without a conversation there is nothing to
    /// continue, so the offer stops.
    func publishChat(conversationID: String?) {
        guard let conversationID, let chat = HandoffChat(conversationID: conversationID) else {
            stop()
            return
        }
        publish(
            activityType: MaxHandoffActivity.chat,
            key: "chat:\(chat.conversationID)",
            title: chat.title ?? String(localized: "Chat"),
            userInfo: handoffUserInfo(for: chat)
        )
    }

    /// Hands one destination over. Chat without a conversation is not a
    /// place to continue, so it publishes nothing.
    func publishScreen(_ selection: Destination?) {
        guard let selection,
            let screen = HandoffScreen(rawValue: selection.rawValue),
            screen != .chat
        else {
            stop()
            return
        }
        publish(
            activityType: MaxHandoffActivity.screen,
            key: "screen:\(screen.rawValue)",
            title: selection.title,
            userInfo: screenHandoffUserInfo(for: screen)
        )
    }

    /// Stops the offer, on closing the window or losing the connection.
    func stop() {
        current?.resignCurrent()
        current?.invalidate()
        current = nil
        currentKey = nil
    }

    private func publish(
        activityType: String, key: String, title: String, userInfo: [String: String]
    ) {
        guard currentKey != key else { return }
        stop()
        let activity = NSUserActivity(activityType: activityType)
        activity.title = title
        activity.userInfo = userInfo
        // Handoff only: Spotlight indexes the chats themselves.
        activity.isEligibleForHandoff = true
        activity.isEligibleForSearch = false
        activity.becomeCurrent()
        current = activity
        currentKey = key
    }
}

/// Publishes the Mac's place whenever the sidebar selection or the open chat
/// changes.
struct MacHandoffPublisher: ViewModifier {
    let handoff: MacHandoff
    let selection: Destination?
    let conversationID: String?

    func body(content: Content) -> some View {
        content
            .onAppear { publish() }
            .onChange(of: selection) { _, _ in publish() }
            .onChange(of: conversationID) { _, _ in publish() }
    }

    private func publish() {
        if selection == .chat, let conversationID {
            handoff.publishChat(conversationID: conversationID)
        } else {
            handoff.publishScreen(selection)
        }
    }
}

extension MacRootView {
    /// Opens what the iPhone handed over: the chat it names, or the screen
    /// it names. A destination this build does not know is ignored.
    func continueHandoff(_ activity: NSUserActivity) {
        guard let route = activity.maxHandoffRoute else { return }
        let open = handoffOpen(for: route)
        guard let destination = Destination(rawValue: open.screen.rawValue) else { return }
        selection = destination
        if let conversationID = open.conversationID {
            openSideChat(conversationID)
        }
    }
}
