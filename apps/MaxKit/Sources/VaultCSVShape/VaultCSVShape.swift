// Task 312: structural review, no imported values or file access.
enum VaultCSVShape {
    // Synthetic layouts only, not claims about particular exporter versions.
    enum Layout: CaseIterable {
        case basic, annotated, titled, dated, typed, tagged

        fileprivate var columns: [String] {
            switch self {
            case .basic: ["name", "url", "username", "password"]
            case .annotated: Self.basic.columns + ["note"]
            case .titled: ["Title", "URL", "Username", "Password", "Notes", "OTPAuth"]
            case .dated:
                ["url", "username", "password", "httpRealm", "formActionOrigin", "guid",
                 "timeCreated", "timeLastUsed", "timePasswordChanged"]
            case .typed:
                ["folder", "favorite", "type", "name", "notes", "fields", "reprompt",
                 "login_uri", "login_username", "login_password", "login_totp"]
            case .tagged:
                ["Title", "Url", "Username", "Password", "OTPAuth", "Favorite", "Archived", "Tags", "Notes"]
            }
        }
    }

    enum Review: Equatable {
        case reject
        case rows(Int)
    }

    /// Inspect a bounded buffer; this function never opens a file. No field
    /// value becomes a string, result, error or diagnostic. An accepted shape
    /// never authorizes a write.
    static func review(_ bytes: [UInt8], as layout: Layout) -> Review {
        guard bytes.count <= 1_048_576, isUTF8Text(bytes) else { return .reject }
        var cursor = ShapeCursor(input: bytes[...])
        let headers = layout.columns
        guard cursor.consumeHeader(headers) else { return .reject }
        var rows = 0
        while !cursor.input.isEmpty {
            guard rows < 1_000, cursor.consumeRow(width: headers.count) else { return .reject }
            rows += 1
        }
        return rows == 0 ? .reject : .rows(rows)
    }

    private static func isUTF8Text(_ bytes: [UInt8]) -> Bool {
        var decoder = UTF8()
        var input = bytes.makeIterator()
        while true {
            switch decoder.decode(&input) {
            case .emptyInput: return true
            case .error: return false
            case .scalarValue(let scalar):
                if scalar.value == 0 { return false }
            }
        }
    }
}

private struct ShapeCursor {
    private static let quote = UInt8(ascii: "\"")
    private static let comma = UInt8(ascii: ",")
    private static let cr = UInt8(ascii: "\r")
    private static let lf = UInt8(ascii: "\n")
    var input: ArraySlice<UInt8>

    mutating func consumeHeader(_ headers: [String]) -> Bool {
        if input.starts(with: [0xEF, 0xBB, 0xBF]) { input.removeFirst(3) }
        for (index, label) in headers.enumerated() {
            if index != 0 && !take(Self.comma) { return false }
            let quoted = take(Self.quote)
            guard input.starts(with: label.utf8) else { return false }
            input.removeFirst(label.utf8.count)
            if quoted && !take(Self.quote) { return false }
        }
        return newline()
    }

    mutating func consumeRow(width: Int) -> Bool {
        for column in 0..<width {
            if column != 0 && !take(Self.comma) { return false }
            guard consumeField() else { return false }
        }
        return input.isEmpty || newline()
    }

    // Length is raw wire bytes, including outer quotes and doubled quotes.
    private mutating func consumeField() -> Bool {
        let start = input.count
        let quoted = take(Self.quote)
        while let byte = input.first {
            guard start - input.count <= 16_384 else { return false }
            if !quoted && (byte == Self.comma || byte == Self.lf || byte == Self.cr) { return true }
            input.removeFirst()
            if byte == Self.quote {
                if !quoted { return false }
                if !take(Self.quote) { return start - input.count <= 16_384 }
            } else if byte == Self.cr && !take(Self.lf) {
                return false
            }
        }
        return !quoted && start - input.count <= 16_384
    }

    private mutating func newline() -> Bool {
        _ = take(Self.cr)
        return take(Self.lf)
    }

    private mutating func take(_ byte: UInt8) -> Bool {
        guard input.first == byte else { return false }
        input.removeFirst()
        return true
    }
}
