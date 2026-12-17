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

/// Joins process-output chunks into complete lines. A pending line is capped at
/// 8 KiB; past the cap the tail is dropped and the line ends with the fixed marker.
public struct EngineInstallLogLineBuffer: Sendable {
    public static let maxLineBytes = 8 * 1024
    public static let truncatedMarker = " …[truncated]"
    private var pending = Data()
    private var dropping = false

    public init() {}

    public mutating func consume(_ chunk: Data) -> [String] {
        var lines: [String] = []
        for byte in chunk {
            if byte == 0x0A || byte == 0x0D {
                finish(&lines)
            } else if !dropping {
                if pending.count < Self.maxLineBytes {
                    pending.append(byte)
                } else {
                    dropping = true
                }
            }
        }
        return lines
    }

    public mutating func flush() -> [String] {
        var lines: [String] = []
        finish(&lines)
        return lines
    }

    private mutating func finish(_ lines: inout [String]) {
        if dropping {
            lines.append(String(decoding: pending, as: UTF8.self) + Self.truncatedMarker)
        } else if !pending.isEmpty {
            lines.append(String(decoding: pending, as: UTF8.self))
        }
        pending.removeAll(keepingCapacity: false); dropping = false
    }
}

/// One read's result from the process pipe, independent of POSIX so tests use a fake reader.
public enum EngineInstallReadResult: Equatable, Sendable {
    case bytes(Data), wouldBlock, eof, failure
}

/// Why one drain turn returned.
public enum EngineInstallDrainOutcome: Equatable, Sendable {
    case drained, budgetReached, stopped, failed
}

/// Reads at most `maxReads` chunks and `maxBytes` bytes in one turn, checking
/// cancellation and the deadline before every read so an endless writer cannot hold it.
public func drainEngineInstallOutput(
    maxBytes: Int = 64 * 1024, maxReads: Int = 16, readSize: Int = 4096,
    isCancelled: () -> Bool = { false }, isPastDeadline: () -> Bool = { false },
    read: (Int) -> EngineInstallReadResult
) -> (chunks: [Data], outcome: EngineInstallDrainOutcome) {
    var chunks: [Data] = [], bytes = 0, reads = 0
    while reads < maxReads, bytes < maxBytes {
        if isCancelled() || isPastDeadline() { return (chunks, .stopped) }
        switch read(readSize) {
        case .bytes(let chunk):
            chunks.append(chunk)
            bytes += chunk.count
            reads += 1
        case .wouldBlock, .eof:
            return (chunks, .drained)
        case .failure:
            return (chunks, .failed)
        }
    }
    return (chunks, .budgetReached)
}
