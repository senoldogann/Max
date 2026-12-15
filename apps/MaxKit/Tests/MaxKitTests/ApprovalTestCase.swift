import Foundation
import XCTest
@testable import MaxKit

/// The fixtures the approval test files share: a running chat, a
/// requested approval in it, and the catalog's English copy of a key.
class ApprovalTestCase: XCTestCase {

    let now = Date(timeIntervalSince1970: 1_000)

    func running() -> ChatTranscript {
        startingRun(with: "Send the reply", at: now, in: .idle(messages: []))
    }

    func requested(
        _ id: String, in transcript: ChatTranscript
    ) -> ChatTranscript {
        applying(
            .approvalRequested(ApprovalRequestedEvent(id: id, category: .send, categories: [.send], summary: "Send the reply to Acme")),
            at: now,
            to: transcript
        )
    }

    /// The catalog's English value for a key, so a test can pin the key's
    /// English copy without depending on the machine's locale.
    func englishString(_ key: String.LocalizationValue, table: String) -> String {
        String(localized: LocalizedStringResource(key, table: table, locale: Locale(identifier: "en_US"), bundle: .module))
    }
}
