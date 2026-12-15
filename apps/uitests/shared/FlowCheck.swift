import XCTest

/// The error a shared UI flow throws at its first failed check (task 476).
///
/// `continueAfterFailure = false` does not stop a Swift async test: after
/// the first failed assertion the rest of the flow kept going, its taps
/// were not performed, the runner restarted, and the log filled with
/// steps that never happened (about 80 s per failing phase), which hid
/// the check that failed first. Every flow checks through `check(_:_:)`
/// and `checkEqual(_:_:_:)` instead, so a failure is recorded where it
/// happened and the throw ends the flow and its test right there. The
/// error XCTest records for the throw repeats the first failure's message.
struct FlowStopped: Error, CustomStringConvertible {
    let message: String

    var description: String { "flow stopped at its first failed check: \(message)" }
}

/// Records an XCTest failure at the caller's line and throws `FlowStopped`
/// when `condition` is false. The message is built only on failure, so it
/// may carry the accessibility tree.
@MainActor
func check(
    _ condition: Bool,
    _ message: @autoclosure () -> String,
    file: StaticString = #filePath,
    line: UInt = #line
) throws {
    guard !condition else { return }
    let text = message()
    XCTFail(text, file: file, line: line)
    throw FlowStopped(message: text)
}

/// `check(_:_:)` for two values that must be equal; the failure names both.
@MainActor
func checkEqual<Value: Equatable>(
    _ actual: Value,
    _ expected: Value,
    _ message: @autoclosure () -> String = "",
    file: StaticString = #filePath,
    line: UInt = #line
) throws {
    try check(
        actual == expected,
        "(\"\(actual)\") is not equal to (\"\(expected)\") - \(message())",
        file: file,
        line: line
    )
}
