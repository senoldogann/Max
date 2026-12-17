import Foundation

/// Task 838: UTC ISO 8601 timestamp used at the start of every engine-install.log line.
public func engineInstallTimestamp(_ date: Date) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime]
    formatter.timeZone = TimeZone(secondsFromGMT: 0)
    return formatter.string(from: date)
}

/// Prefixes each non-empty line with the same UTC ISO timestamp, so multiline messages
/// and installer output always stay parseable by line.
public func engineInstallLogText(_ message: String, at date: Date) -> String {
    let lines = message.split(whereSeparator: \.isNewline)
    guard !lines.isEmpty else { return "" }
    let stamp = engineInstallTimestamp(date)
    return lines.map { "\(stamp) \($0)" }.joined(separator: "\n") + "\n"
}

/// The one summary line written for an install attempt: previous and bundled build,
/// elapsed wall milliseconds, and the outcome token.
public func engineInstallSummaryMessage(
    from: String?, to: String?, milliseconds: Int, outcome: String
) -> String {
    let start = value(from)
    let end = value(to)
    let result = value(outcome)
    return "Install summary: from=\(start) to=\(end) ms=\(max(0, milliseconds)) outcome=\(result)"
}

private func value(_ text: String?) -> String {
    let trimmed = text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    return trimmed.isEmpty ? "none" : trimmed
}

/// Joins arbitrary process-output chunks into complete lines; each line is written with
/// its own timestamp, and a trailing partial line is flushed when the process ends.
public struct EngineInstallLogLineBuffer: Sendable {
    private var pending = Data()

    public init() {}

    public mutating func consume(_ chunk: Data) -> [String] {
        pending.append(chunk)
        var lines: [String] = []
        while let end = pending.firstIndex(where: { $0 == 0x0A || $0 == 0x0D }) {
            let line = pending.subdata(in: pending.startIndex..<end)
            pending = pending.subdata(in: pending.index(after: end)..<pending.endIndex)
            if !line.isEmpty { lines.append(String(decoding: line, as: UTF8.self)) }
        }
        return lines
    }

    public mutating func flush() -> [String] {
        guard !pending.isEmpty else { return [] }
        let line = String(decoding: pending, as: UTF8.self)
        pending.removeAll()
        return [line]
    }
}
