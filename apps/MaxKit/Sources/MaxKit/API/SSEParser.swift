import Foundation

/// One parsed server-sent event frame.
public struct SSEFrame: Equatable, Sendable {
    public var id: String?
    public var event: String?
    public var data: String

    public init(id: String?, event: String?, data: String) {
        self.id = id
        self.event = event
        self.data = data
    }
}

/// A pure, incremental parser for server-sent event streams.
///
/// Feed it bytes as they arrive; it returns a frame each time a blank line
/// ends one. It follows the SSE spec: lines starting with `:` are comment
/// pings and are ignored, multiple `data:` lines join with `\n`, and `id:`
/// may appear before or after the data lines. A frame with no data lines is
/// discarded. A partial line is held until its newline arrives.
public struct SSEParser: Sendable {
    private var pending = Data()
    private var currentID: String?
    private var currentEvent: String?
    private var dataLines: [String] = []

    public init() {}

    /// Feed raw bytes; returns every frame completed by this chunk.
    public mutating func feed(_ bytes: Data) -> [SSEFrame] {
        pending.append(bytes)
        var frames: [SSEFrame] = []
        while let newlineIndex = pending.firstIndex(of: 0x0A) {
            let lineData = pending[..<newlineIndex]
            pending.removeSubrange(...newlineIndex)
            let line = String(decoding: lineData, as: UTF8.self)
            if let frame = processLine(line) {
                frames.append(frame)
            }
        }
        return frames
    }

    /// Feed one already-split line (without its newline); returns the frame
    /// it completes, if any. A blank line dispatches the pending frame.
    public mutating func feedLine(_ line: String) -> SSEFrame? {
        processLine(line)
    }

    private mutating func processLine(_ rawLine: String) -> SSEFrame? {
        let line = rawLine.hasSuffix("\r") ? String(rawLine.dropLast()) : rawLine
        if line.isEmpty {
            return dispatch()
        }
        if line.hasPrefix(":") {
            return nil
        }
        let field: String
        let value: String
        if let colonIndex = line.firstIndex(of: ":") {
            field = String(line[..<colonIndex])
            var rest = line[line.index(after: colonIndex)...]
            if rest.hasPrefix(" ") {
                rest = rest.dropFirst()
            }
            value = String(rest)
        } else {
            field = line
            value = ""
        }
        switch field {
        case "data":
            dataLines.append(value)
        case "event":
            currentEvent = value
        case "id":
            if !value.contains("\0") {
                currentID = value
            }
        default:
            break
        }
        return nil
    }

    private mutating func dispatch() -> SSEFrame? {
        defer {
            currentID = nil
            currentEvent = nil
            dataLines = []
        }
        guard !dataLines.isEmpty else {
            return nil
        }
        return SSEFrame(
            id: currentID,
            event: currentEvent,
            data: dataLines.joined(separator: "\n")
        )
    }
}
