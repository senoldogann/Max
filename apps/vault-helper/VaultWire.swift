import Foundation

/// Wire data only, not a permission to execute a request (task 309).
enum VaultWireRequest: Equatable {
    case get(String)
    case put(String, String)
    case delete(String)
    case list
}

enum VaultWireFailure: String, Error {
    case invalidRequest = "invalid_request"
    case unsupportedVersion = "unsupported_version"
    case denied
}

/// Pure v1 framing. Not linked into an app or helper target. It has no
/// storage, process or identity handling; all unauthenticated requests fail.
enum VaultWire {
    private static let maxBlobBytes = 64 * 1024
    /// The engine's JSON encoding may use six bytes to escape one blob byte.
    private static let maxFrameBytes = 6 * maxBlobBytes + 1024
    private static let accountPrefix = "vault_acct_"

    static func parse(_ frame: Data) -> Result<VaultWireRequest, VaultWireFailure> {
        guard frame.count <= maxFrameBytes, frame.last == 10,
              String(data: frame, encoding: .utf8) != nil
        else { return .failure(.invalidRequest) }
        let body = frame.dropLast()
        guard let fields = jsonObject(body, kind: .frame),
              let version = fields["v"] as? NSNumber
        else { return .failure(.invalidRequest) }
        guard version.stringValue == "1" else { return .failure(.unsupportedVersion) }
        let keys = Set(fields.keys)
        switch fields["op"] as? String {
        case "list" where keys == ["v", "op"]:
            return .success(.list)
        case "get" where keys == ["v", "op", "account"]:
            guard let account = validAccount(fields["account"]) else {
                return .failure(.invalidRequest)
            }
            return .success(.get(account))
        case "delete" where keys == ["v", "op", "account"]:
            guard let account = validAccount(fields["account"]) else {
                return .failure(.invalidRequest)
            }
            return .success(.delete(account))
        case "put" where keys == ["v", "op", "account", "blob"]:
            guard let account = validAccount(fields["account"]),
                  let blob = fields["blob"] as? String,
                  blob.utf8.count <= maxBlobBytes,
                  jsonObject(Data(blob.utf8), kind: .blob) != nil
            else { return .failure(.invalidRequest) }
            return .success(.put(account, blob))
        default:
            return .failure(.invalidRequest)
        }
    }

    /// The only reply this slice can produce. No parsed account or blob is
    /// returned, even for syntactically valid requests.
    static func replyToUnauthenticatedFrame(_ frame: Data) -> Data {
        let failure: VaultWireFailure
        switch parse(frame) {
        case .success: failure = .denied
        case .failure(let reason): failure = reason
        }
        return Data("{\"v\":1,\"ok\":false,\"error\":\"\(failure.rawValue)\",\"osstatus\":null}\n".utf8)
    }

    private static func validAccount(_ raw: Any?) -> String? {
        guard let account = raw as? String, account.hasPrefix(accountPrefix) else { return nil }
        let suffix = account.utf8.dropFirst(accountPrefix.utf8.count)
        guard suffix.count == 32, suffix.allSatisfy({ byte in
            switch byte {
            case 45, 48...57, 65...90, 95, 97...122: return true
            default: return false
            }
        }) else { return nil }
        return account
    }

    private enum ObjectKind { case frame, blob }

    /// Foundation accepts trailing commas. Reject those outside strings before
    /// decoding either object. Only the frame is flat and has unique fields;
    /// the blob's contents stay opaque.
    private static func jsonObject(_ body: Data, kind: ObjectKind) -> [String: Any]? {
        var quoted = false
        var escaped = false
        var afterComma = false
        var opened = false
        var members = 0
        for byte in body {
            if quoted {
                if escaped {
                    escaped = false
                } else if byte == 92 {
                    escaped = true
                } else if byte == 34 {
                    quoted = false
                }
                continue
            }
            switch byte {
            case 9, 32: continue
            case 10, 13:
                guard kind == .blob else { return nil }
                continue
            case 93, 125:
                guard !afterComma else { return nil }
            case 34: quoted = true
            default: break
            }
            afterComma = byte == 44
            guard kind == .frame else { continue }
            switch byte {
            case 123:
                guard !opened else { return nil }
                opened = true
            case 58:
                members += 1
                guard members <= 4 else { return nil }
            case 34, 44, 45, 48...57, 125: break
            default: return nil
            }
        }
        // A duplicate frame key is overwritten by Foundation, leaving fewer keys than colons.
        guard let fields = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
              kind == .blob || fields.count == members
        else { return nil }
        return fields
    }
}
