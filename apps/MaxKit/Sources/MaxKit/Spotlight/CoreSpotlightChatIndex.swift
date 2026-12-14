@preconcurrency import CoreSpotlight
import Foundation
import OSLog
import UniformTypeIdentifiers

private let spotlightLogger = Logger(subsystem: "dev.senoldogan.max", category: "spotlight")

/// The one place CoreSpotlight is called: the plain values from
/// `SpotlightChat.swift` become searchable items here.
///
/// Spotlight is a convenience: a chat that failed to index still shows in
/// the drawer and the app, so a failure is logged and not shown. The next
/// load replaces the same identifiers and repairs it.
public struct CoreSpotlightChatIndex: SpotlightChatIndexing {
    public init() {}

    public func index(_ chats: [SpotlightChat]) async {
        guard !chats.isEmpty else { return }
        let items = chats.map(spotlightItem(for:))
        await withCheckedContinuation { continuation in
            CSSearchableIndex.default().indexSearchableItems(items) { error in
                if let error {
                    spotlightLogger.warning(
                        "index failed: count=\(items.count) error=\(error.localizedDescription, privacy: .public)")
                }
                continuation.resume()
            }
        }
    }

    public func remove(conversationIDs: [String]) async {
        guard !conversationIDs.isEmpty else { return }
        let identifiers = conversationIDs.map(spotlightChatIdentifier(for:))
        await withCheckedContinuation { continuation in
            CSSearchableIndex.default().deleteSearchableItems(withIdentifiers: identifiers) { error in
                if let error {
                    spotlightLogger.warning(
                        "remove failed: count=\(identifiers.count) error=\(error.localizedDescription, privacy: .public)")
                }
                continuation.resume()
            }
        }
    }

    public func removeAllChats() async {
        await withCheckedContinuation { continuation in
            CSSearchableIndex.default().deleteSearchableItems(
                withDomainIdentifiers: [spotlightChatDomainIdentifier]
            ) { error in
                if let error {
                    spotlightLogger.warning(
                        "remove all failed: error=\(error.localizedDescription, privacy: .public)")
                }
                continuation.resume()
            }
        }
    }
}

/// The searchable item for one chat: its identifier, its domain and its
/// values.
public func spotlightItem(for chat: SpotlightChat) -> CSSearchableItem {
    CSSearchableItem(
        uniqueIdentifier: chat.identifier,
        domainIdentifier: spotlightChatDomainIdentifier,
        attributeSet: spotlightAttributeSet(for: spotlightAttributes(for: chat))
    )
}

/// The attribute set for one chat's values.
public func spotlightAttributeSet(for attributes: SpotlightChatAttributes) -> CSSearchableItemAttributeSet {
    let set = CSSearchableItemAttributeSet(contentType: .text)
    set.title = attributes.title
    set.contentDescription = attributes.contentDescription
    set.keywords = attributes.keywords
    set.contentModificationDate = attributes.contentModificationDate
    return set
}

extension NSUserActivity {
    /// The conversation a tapped Spotlight result stands for, or nil when
    /// this activity is not a Max chat result.
    ///
    /// Spotlight hands the app an activity of type `CSSearchableItemActionType`
    /// whose `userInfo` holds the identifier the item was indexed under.
    public var maxSpotlightConversationID: String? {
        guard activityType == CSSearchableItemActionType,
            let identifier = userInfo?[CSSearchableItemActivityIdentifier] as? String
        else { return nil }
        return spotlightConversationID(fromIdentifier: identifier)
    }
}
