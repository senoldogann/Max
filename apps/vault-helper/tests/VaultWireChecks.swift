// Task 309: v1 wire checks only. These fixtures never open an app profile or a vault.
import Foundation

private let account = "vault_acct_" + String(repeating: "A", count: 30) + "_-"
private let marker = "{\"fixture\":\"not a credential\"}"

private func frame(_ object: String) -> Data {
    Data((object + "\n").utf8)
}

private func put(_ blob: String) -> Data {
    let object: [String: Any] = ["v": 1, "op": "put", "account": account, "blob": blob]
    let encoded = try! JSONSerialization.data(withJSONObject: object)
    return encoded + Data([10])
}

private func expect(_ condition: @autoclosure () -> Bool, _ label: String) {
    guard condition() else { fatalError("Vault wire fixture failed: \(label)") }
}

private func checkValidRequests() {
    let get = frame("{\"v\":1,\"op\":\"get\",\"account\":\"\(account)\"}")
    let delete = frame("{\"account\":\"\(account)\", \"op\":\"delete\",\"v\":1}")
    let list = frame(" { \"op\" : \"list\", \"v\":1 } \t")
    expect(VaultWire.parse(get) == .success(.get(account)), "get shape")
    expect(VaultWire.parse(delete) == .success(.delete(account)), "delete shape")
    expect(VaultWire.parse(list) == .success(.list), "list shape, order and spaces")
    expect(VaultWire.parse(put(marker)) == .success(.put(account, marker)), "opaque blob")
    let maximal = "{\"fixture\":\"" + String(repeating: "z", count: 65_536 - 14) + "\"}"
    expect(maximal.utf8.count == 65_536, "boundary fixture size")
    expect(VaultWire.parse(put(maximal)) == .success(.put(account, maximal)), "64 KiB is accepted")
    expect(VaultWire.parse(put(maximal + " ")) == .failure(.invalidRequest), "over 64 KiB")

    // Python's ensure_ascii can expand every byte of this valid UTF-8 blob sixfold.
    let asciiPrefix = "{\"v\":1,\"op\":\"put\",\"account\":\"\(account)\",\"blob\":\"{\\\"fixture\\\":\\\""
    let expanded = frame(asciiPrefix + String(repeating: "\\u007f", count: 65_536 - 14) + "\\\"}\"}")
    let opaque = "{\"fixture\":\"" + String(repeating: "\u{7f}", count: 65_536 - 14) + "\"}"
    expect(VaultWire.parse(expanded) == .success(.put(account, opaque)), "maximal ASCII expansion")
}

private func checkInvalidFrames() {
    let badFrames: [Data] = [
        Data(), Data([0xff, 10]), Data("{\"v\":1,\"op\":\"list\"}".utf8),
        frame("[]"), frame("{}"), frame("{\"v\":1,\"op\":\"list\"}{}"),
        frame("{\n\"v\":1,\"op\":\"list\"}"),
        frame("{\"v\":1,\"op\":\"list\"}\n{\"v\":1,\"op\":\"list\"}"),
        frame("{\"v\":1,\"op\":\"list\"}\n"),
        frame("{\"v\":1,\"op\":\"list\",\"op\":\"list\"}"),
        frame(#"{"v":1,"op":"list","\u006fp":"list"}"#),
        frame("{\"v\":true,\"op\":\"list\"}"),
        frame("{\"v\":1.0,\"op\":\"list\"}"), frame("{\"v\":\"1\",\"op\":\"list\"}"),
        frame("{\"v\":1,\"op\":\"unknown\"}"), frame("{\"v\":1,\"op\":\"get\"}"),
        frame("{\"v\":1,\"op\":\"list\",\"account\":\"\(account)\"}"),
        frame("{\"v\":1,\"op\":\"get\",\"account\":\"\(account)\",\"extra\":0}"),
        frame("{\"v\":1,\"op\":\"put\",\"account\":\"\(account)\",\"blob\":{}}"),
        frame("{\"v\":1,\"op\":\"get\",\"account\":\"outside-namespace\"}"),
        frame("{\"v\":1,\"op\":\"get\",\"account\":\"\(account)A\"}"),
        frame("{\"v\":1,\"op\":\"get\",\"account\":\"\(account.dropLast())/\"}"),
        Data(repeating: 32, count: 400_000) + Data([10]),
        put("[]"), put("42"), put("null"), put("invalid object")
    ]
    for (index, bad) in badFrames.enumerated() {
        expect(VaultWire.parse(bad) == .failure(.invalidRequest), "invalid case \(index + 1)")
    }
    expect(VaultWire.parse(frame("{\"v\":2,\"op\":\"list\"}")) == .failure(.unsupportedVersion),
           "unknown integer version")
}

/// Task 309 review: Foundation accepts trailing commas, including in nested JSON.
private func checkTrailingCommas() {
    let bad: [(String, Data)] = [
        ("outer", frame(#"{"v":1,"op":"list",}"#)),
        ("outer whitespace", frame("{\"v\":1,\"op\":\"list\", \t}")),
        ("blob", put(#"{"fixture":1,}"#)),
        ("nested object", put("{\"fixture\":{\"x\":true,\n }}")),
        ("nested array", put("{\"fixture\":[1, \r\n\t]}"))
    ]
    let accepted = bad.compactMap { name, input in
        VaultWire.parse(input) == .failure(.invalidRequest) ? nil : name
    }
    expect(accepted.isEmpty, "trailing commas accepted: \(accepted)")
    let literal = #"{"fixture":["a,}","b, ]","c\",}","d\\",{"x":1}]}"#
    expect(VaultWire.parse(put(literal)) == .success(.put(account, literal)),
           "quoted punctuation, escapes and ordinary separators")
    let formatted = "{\r\n\"fixture\": [1,\n2],\t\"next\":true\n}"
    expect(VaultWire.parse(put(formatted)) == .success(.put(account, formatted)),
           "valid whitespace inside the opaque object is preserved")
}

private func checkUnauthenticatedReplies() {
    let fixtures: [(Data, String)] = [
        (frame("{\"v\":1,\"op\":\"get\",\"account\":\"\(account)\"}"), "denied"),
        (frame("{\"v\":1,\"op\":\"delete\",\"account\":\"\(account)\"}"), "denied"),
        (frame("{\"v\":1,\"op\":\"list\"}"), "denied"),
        (put(marker), "denied"),
        (frame("{\"v\":2,\"op\":\"list\"}"), "unsupported_version"),
        (frame(#"{"v":1,"op":"list",}"#), "invalid_request"),
        (put(#"{"fixture":[1,]}"#), "invalid_request"),
        (frame("bad request"), "invalid_request")
    ]
    for (frame, code) in fixtures {
        let reply = VaultWire.replyToUnauthenticatedFrame(frame)
        let object = (try? JSONSerialization.jsonObject(with: reply)) as? [String: Any]
        expect(Set(object?.keys.map { $0 } ?? []) == ["v", "ok", "error", "osstatus"],
               "failure uses only fixed v1 fields")
        expect(object?["v"] as? Int == 1 && object?["ok"] as? Bool == false,
               "fails closed")
        expect(object?["error"] as? String == code && object?["osstatus"] is NSNull,
               "fixed typed error with null status")
    }
}

checkValidRequests()
checkInvalidFrames()
checkTrailingCommas()
checkUnauthenticatedReplies()
print("Vault v1 wire checks passed (synthetic only)")
