import Foundation
import MaxKit
import SwiftUI

/// Publishes where the owner is on the iPhone, so the Mac offers the same
/// chat or tab, and nothing else.
///
/// Only one activity is current at a time, and re-publishing the same place
/// is a no-op, for the same reason as the Mac's `MacHandoff`: a new activity
/// for an unchanged place makes the other device's offer flicker.
@MainActor
final class IOSHandoff {
    private var current: NSUserActivity?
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

    /// Hands one tab over. The phone's other screens live in the profile
    /// sheet, so only the four tabs are offered from here; the Mac maps the
    /// rest of its destinations the other way.
    func publishScreen(_ selection: Destination) {
        guard let screen = HandoffScreen(rawValue: selection.rawValue) else {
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

    /// Stops the offer, when the app goes away.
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
        activity.isEligibleForHandoff = true
        activity.isEligibleForSearch = false
        activity.becomeCurrent()
        current = activity
        currentKey = key
    }
}

/// Publishes the phone's place whenever the tab or the open chat changes.
struct IOSHandoffPublisher: ViewModifier {
    let handoff: IOSHandoff
    let selection: Destination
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
        } else if selection == .chat {
            handoff.stop()
        } else {
            handoff.publishScreen(selection)
        }
    }
}
