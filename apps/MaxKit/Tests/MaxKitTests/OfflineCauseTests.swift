import Foundation
import XCTest
@testable import MaxKit

/// The rule that names why Max on the Mac cannot be reached: what one
/// failed call says, how fresh the last answer was, and the line the
/// read-only chat shows for it.
@MainActor
final class OfflineCauseTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)
    private let calendar = Calendar(identifier: .gregorian)
    private let english = Locale(identifier: "en")
    private let turkish = Locale(identifier: "tr")

    // MARK: - What one failed call says

    func testAnOfflinePhoneIsItsOwnReason() {
        XCTAssertEqual(unreachableReason(for: URLError(.notConnectedToInternet)), .phoneOffline)
    }

    /// The Mac's MagicDNS name has no answer without Tailscale, so the
    /// failed lookup names the switch to turn on.
    func testATailnetNameThatDoesNotResolveIsTailscaleOff() {
        XCTAssertEqual(unreachableReason(for: MaxClientError.tailnetUnreachable), .tailscaleOff)
        XCTAssertEqual(unreachableReason(for: URLError(.cannotFindHost)), .tailscaleOff)
        XCTAssertEqual(unreachableReason(for: URLError(.dnsLookupFailed)), .tailscaleOff)
    }

    /// Everything else that leaves the chat read-only is the Mac not
    /// answering: a refused connection, a timeout, or the proxy in front
    /// of a stopped maxd.
    func testEveryOtherConnectionFailureIsTheMacNotAnswering() {
        XCTAssertEqual(unreachableReason(for: URLError(.cannotConnectToHost)), .noAnswer)
        XCTAssertEqual(unreachableReason(for: URLError(.timedOut)), .noAnswer)
        XCTAssertEqual(
            unreachableReason(for: MaxClientError.http(statusCode: 502, body: "")), .noAnswer
        )
        XCTAssertEqual(unreachableReason(for: MaxClientError.invalidResponse), .noAnswer)
    }

    // MARK: - The likely cause

    /// A failure the owner can fix on this iPhone keeps its own cause,
    /// whatever the history says: turning the switch on is the whole fix.
    func testAFailureOfThisPhoneStaysItsOwnCause() {
        let seen = now.addingTimeInterval(-60)
        XCTAssertEqual(
            offlineCause(reason: .phoneOffline, lastSeenAt: seen, now: now), .phoneOffline
        )
        XCTAssertEqual(
            offlineCause(reason: .tailscaleOff, lastSeenAt: seen, now: now), .tailscaleOff
        )
        XCTAssertEqual(offlineCause(reason: .phoneOffline, lastSeenAt: nil, now: now), .phoneOffline)
    }

    /// A Mac that never answered is not asleep: there is nothing to wake.
    func testAMacThatNeverAnsweredIsNewOrNotRunning() {
        XCTAssertEqual(offlineCause(reason: .noAnswer, lastSeenAt: nil, now: now), .neverReached)
    }

    /// The Mac answered minutes before it went quiet, so it went to sleep
    /// under its owner; the line can say so.
    func testAQuietMacThatAnsweredMinutesAgoReadsAsAsleep() {
        let seen = now.addingTimeInterval(-5 * 60)
        XCTAssertEqual(
            offlineCause(reason: .noAnswer, lastSeenAt: seen, now: now), .macAsleep(lastSeenAt: seen)
        )
    }

    /// A Mac falls asleep after minutes without use, so an answer older
    /// than the window means the Mac has been gone for longer than a nap.
    func testTheAsleepWindowClosesAfterTwentyMinutes() {
        let inside = now.addingTimeInterval(-offlineAsleepWindow)
        XCTAssertEqual(
            offlineCause(reason: .noAnswer, lastSeenAt: inside, now: now),
            .macAsleep(lastSeenAt: inside)
        )
        let outside = now.addingTimeInterval(-offlineAsleepWindow - 1)
        XCTAssertEqual(
            offlineCause(reason: .noAnswer, lastSeenAt: outside, now: now),
            .macOffTheNetwork(lastSeenAt: outside)
        )
    }

    // MARK: - The sentence

    func testTheEnglishSentenceNamesTheCauseAndWhatToDo() {
        let seen = now.addingTimeInterval(-5 * 60)
        XCTAssertEqual(
            offlineCauseSentence(cause: .macAsleep(lastSeenAt: seen), now: now, locale: english),
            "It was last seen 5 min ago and has gone quiet, so your Mac is probably asleep. Wake it, then try again."
        )
    }

    func testTheTurkishSentenceNamesTheCauseAndWhatToDo() {
        let seen = now.addingTimeInterval(-5 * 60)
        XCTAssertEqual(
            offlineCauseSentence(cause: .macOffTheNetwork(lastSeenAt: seen), now: now, locale: turkish),
            "En son 5 dk önce görüldü; Mac ya kapalı ya ağdan kopmuş ya da Max çalışmıyor. Mac’i kontrol et, sonra tekrar dene."
        )
    }

    /// The gap is coarse on purpose: minutes, then hours, then days, then
    /// weeks, since the length of the gap is the whole point of the number.
    func testTheGapGrowsFromMinutesToHoursToDays() {
        XCTAssertEqual(lastSeenAgoText(now, now: now, locale: english), "just now")
        XCTAssertEqual(
            lastSeenAgoText(now.addingTimeInterval(-5 * 60), now: now, locale: english), "5 min ago"
        )
        XCTAssertEqual(
            lastSeenAgoText(now.addingTimeInterval(-3 * 3600), now: now, locale: english),
            "3 hours ago"
        )
        XCTAssertEqual(
            lastSeenAgoText(now.addingTimeInterval(-4 * 86_400), now: now, locale: english),
            "4 days ago"
        )
        XCTAssertEqual(
            lastSeenAgoText(now.addingTimeInterval(-15 * 86_400), now: now, locale: english),
            "2 weeks ago"
        )
        XCTAssertEqual(
            lastSeenAgoText(now.addingTimeInterval(-3 * 3600), now: now, locale: turkish),
            "3 sa önce"
        )
    }

    /// The causes that need no history still say what to do on this phone.
    func testASentenceForEachCauseThatNeedsNoHistory() {        XCTAssertEqual(
            offlineCauseSentence(cause: .phoneOffline, now: now, locale: english),
            "This iPhone is offline. Connect it to the internet, then try again."
        )
        XCTAssertEqual(
            offlineCauseSentence(cause: .tailscaleOff, now: now, locale: english),
            "Tailscale is off on this iPhone. Turn it on, then try again."
        )
        XCTAssertEqual(
            offlineCauseSentence(cause: .neverReached, now: now, locale: english),
            "This iPhone hasn’t reached it yet. Check that the Mac is awake, running Max, and on Tailscale, then try again."
        )
    }

    // MARK: - The session's cause

    /// The phone keeps when maxd last answered, so a lost connection can
    /// name a cause; a chat with no failure to explain names none.
    func testThePhoneNamesACauseAfterALostConnection() async throws {
        let session = try makeSession(defaults: try makeDefaults())
        session.markReached(at: now.addingTimeInterval(-5 * 60))
        XCTAssertNil(session.lostCause(now: now))

        await session.applyConnectionSignal(
            .unreachable, error: URLError(.cannotConnectToHost), saveCache: false
        )

        let seen = now.addingTimeInterval(-5 * 60)
        XCTAssertEqual(session.lostCause(now: now), .macAsleep(lastSeenAt: seen))
        // The stored time stays put, so the same loss read an hour later
        // says the Mac is off the network, not asleep.
        XCTAssertEqual(
            session.lostCause(now: now.addingTimeInterval(60 * 60)),
            .macOffTheNetwork(lastSeenAt: seen)
        )
    }

    /// The Mac runs maxd itself and keeps no last-seen time, so its own
    /// screens say why it is not answering; it never shows the phone's line.
    func testTheMacNamesNoCause() async throws {
        let session = try makeSession(defaults: nil)
        session.markReached(at: now.addingTimeInterval(-5 * 60))

        await session.applyConnectionSignal(
            .unreachable, error: URLError(.cannotConnectToHost), saveCache: false
        )

        XCTAssertNil(session.lastReachedAt)
        XCTAssertNil(session.lostCause(now: now))
    }

    /// A token rejection is maxd answering, so no offline cause applies.
    func testARejectedTokenNamesNoCause() async throws {
        let session = try makeSession(defaults: try makeDefaults())
        session.markReached(at: now.addingTimeInterval(-5 * 60))

        await session.applyConnectionSignal(
            .unauthorized, error: MaxClientError.http(statusCode: 401, body: ""), saveCache: false
        )

        XCTAssertNil(session.lostCause(now: now))
    }

    // MARK: - The store

    func testTheStoreKeepsTheLastAnswer() throws {
        let defaults = try makeDefaults()
        let store = LastReachedStore(defaults: defaults)
        XCTAssertNil(store.load())

        store.save(now)

        XCTAssertEqual(LastReachedStore(defaults: defaults).load(), now)
    }

    func testASessionLoadsTheStoredTimeAndWritesItAtMostOnceAMinute() throws {
        let defaults = try makeDefaults()
        LastReachedStore(defaults: defaults).save(now.addingTimeInterval(-120))
        let session = try makeSession(defaults: defaults)
        XCTAssertEqual(session.lastReachedAt, now.addingTimeInterval(-120))

        // A poll ten seconds after the stored time does not write again…
        session.markReached(at: now.addingTimeInterval(-110))
        XCTAssertEqual(LastReachedStore(defaults: defaults).load(), now.addingTimeInterval(-120))
        XCTAssertEqual(session.lastReachedAt, now.addingTimeInterval(-110))

        // …and one a minute later does.
        session.markReached(at: now.addingTimeInterval(-60))
        XCTAssertEqual(LastReachedStore(defaults: defaults).load(), now.addingTimeInterval(-60))
    }

    // MARK: - Helpers

    private func makeDefaults() throws -> UserDefaults {
        let suite = "OfflineCauseTests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock { defaults.removePersistentDomain(forName: suite) }
        return defaults
    }

    private func makeSession(defaults: UserDefaults?) throws -> ChatSession {
        let configuration = URLSessionConfiguration.ephemeral
        let client = MaxClient(
            baseURL: URL(string: "http://maxd.test")!,
            deviceToken: "test-token",
            session: URLSession(configuration: configuration),
            diagnostics: DiagnosticsLog(snapshotStore: nil, limit: 200)
        )
        let session = ChatSession(
            client: client, speaker: OfflineCauseSilentSpeaker(), cacheStore: nil,
            lastReached: defaults.map { LastReachedStore(defaults: $0) }
        )
        addTeardownBlock { @MainActor in session.stopWatching() }
        return session
    }
}

/// Records sentences nowhere: nothing here is spoken.
@MainActor
private final class OfflineCauseSilentSpeaker: ReplySpeaking {
    var isSpeaking = false
    var onSpeakingChanged: (@MainActor (Bool) -> Void)?

    func enqueue(_ sentence: String, language: String) {}
    func stop() {}
}
