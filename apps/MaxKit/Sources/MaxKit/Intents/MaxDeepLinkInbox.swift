import Foundation
import Observation

/// The links waiting for a view to take them, oldest first.
///
/// Pure, so the inbox's order and its cap are covered without a view.
struct MaxDeepLinkQueue: Equatable {

    /// The most links kept while nothing listens. A burst from Shortcuts
    /// runs in order; a backlog older than this is not what the owner is
    /// waiting for any more.
    static let capacity = 8

    private(set) var links: [MaxDeepLink] = []

    /// Adds `link`, dropping the oldest when the queue is full.
    mutating func append(_ link: MaxDeepLink) {
        links.append(link)
        if links.count > Self.capacity {
            links.removeFirst(links.count - Self.capacity)
        }
    }

    /// Every waiting link, in order, and empties the queue.
    mutating func drain() -> [MaxDeepLink] {
        defer { links.removeAll() }
        return links
    }
}

/// Where an App Intent leaves its link.
///
/// Siri and the Shortcuts app run an intent in the app's own process, but
/// not always with a window on screen: a link delivered before the root
/// view exists waits here, and the first root view to appear takes it. The
/// version is what a view watches, since the same link twice is two
/// deliveries and one link is not a new one.
@MainActor
@Observable
public final class MaxDeepLinkInbox {

    /// The one inbox both apps read.
    public static let shared = MaxDeepLinkInbox()

    /// How many links were delivered so far. A view remembers the number it
    /// handled, so it never handles one twice.
    public private(set) var deliveredCount = 0

    private var waiting = MaxDeepLinkQueue()

    init() {}

    /// Hands `link` to the views, or keeps it until one takes it.
    public func deliver(_ link: MaxDeepLink) {
        waiting.append(link)
        deliveredCount += 1
    }

    /// The links not taken yet, oldest first, for the view that is taking
    /// them now.
    public func take() -> [MaxDeepLink] {
        waiting.drain()
    }

    /// What still waits, for the tests.
    var waitingLinks: [MaxDeepLink] {
        waiting.links
    }
}
