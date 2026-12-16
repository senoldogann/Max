import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest

/// The local maxd's attachment routes over plain HTTP, authenticated with
/// the local device token the runner's data directory holds (the same file
/// `PolicyAPI` reads). The attachment UI tests seed a chat through the API
/// exactly as an app sends one (`docs/composer-attachments.md`): create the
/// conversation, `PUT` the image under a client-picked id, then `POST` the
/// message naming it. Seeding before launch makes the seeded chat the
/// newest one with messages, which is the chat the app reopens.
struct AttachmentAPI {
    enum Failure: Error {
        case notHTTP
        case unexpectedStatus(Int, String)
        case badFixture
    }

    private let baseURL = E2EHarness.engineURL
    private let token: String

    @MainActor
    init() throws {
        let dataDirectory = try E2EHarness.requireDataDirectory()
        let tokenURL = URL(fileURLWithPath: dataDirectory)
            .appendingPathComponent("local-device-token")
        token = try String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `POST /v1/conversations`: a fresh chat for the seeded message.
    func createConversation() async throws -> String {
        let (data, response) = try await send(
            "v1/conversations", method: "POST", body: Data("{}".utf8),
            contentType: "application/json", headers: [:]
        )
        try check(response, data: data)
        return try JSONDecoder().decode(Conversation.self, from: data).id
    }

    /// `PUT /v1/attachments/{id}`: the fixture PNG under a fresh
    /// client-picked id, named for the conversation it belongs to.
    /// Returns the attachment id the message then claims.
    func uploadImage(conversationID: String) async throws -> String {
        let png = try Self.makePNG(width: 800, height: 600)
        let attachmentID = UUID().uuidString.lowercased()
        let (data, response) = try await send(
            "v1/attachments/\(attachmentID)", method: "PUT", body: png,
            contentType: "image/png",
            headers: [
                "X-Max-Conversation-Id": conversationID,
                "X-Max-Filename": Self.encodedName("e2e-photo.png"),
            ]
        )
        try check(response, data: data)
        return attachmentID
    }

    /// `PUT /v1/attachments/{id}`: the fixture MP4 under a fresh
    /// client-picked id. Returns the attachment id the message
    /// then claims.
    func uploadVideo(conversationID: String) async throws -> String {
        guard let mp4 = Data(base64Encoded: Self.mp4Base64) else {
            throw Failure.badFixture
        }
        let attachmentID = UUID().uuidString.lowercased()
        let (data, response) = try await send(
            "v1/attachments/\(attachmentID)", method: "PUT", body: mp4,
            contentType: "video/mp4",
            headers: [
                "X-Max-Conversation-Id": conversationID,
                "X-Max-Filename": Self.encodedName("e2e-video.mp4"),
            ]
        )
        try check(response, data: data)
        return attachmentID
    }

    /// `POST /v1/conversations/{id}/messages`: the owner message carrying
    /// the uploaded attachment. The scripted provider takes images and
    /// answers with the fixture's next turn, so the phase needs the
    /// chat fixture.
    func sendMessage(
        conversationID: String, attachmentID: String, text: String = "E2E fotoğrafı"
    ) async throws {
        let body = try JSONSerialization.data(withJSONObject: [
            "text": text,
            "message_id": UUID().uuidString.lowercased(),
            "attachment_ids": [attachmentID],
        ])
        let (data, response) = try await send(
            "v1/conversations/\(conversationID)/messages", method: "POST",
            body: body, contentType: "application/json", headers: [:]
        )
        try check(response, data: data)
    }

    private struct Conversation: Decodable {
        let id: String
    }

    /// A solid PNG of the given pixel size, encoded with ImageIO:
    /// 800x600, so the sent tile's 160 pt bound is what the flow
    /// measures, not a tiny picture's own size (task 903).
    private static func makePNG(width: Int, height: Int) throws -> Data {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
            let context = CGContext(
                data: nil, width: width, height: height, bitsPerComponent: 8,
                bytesPerRow: 0, space: space,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            )
        else { throw Failure.badFixture }
        context.setFillColor(CGColor(red: 0.2, green: 0.4, blue: 0.8, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        guard let image = context.makeImage() else { throw Failure.badFixture }
        let output = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(
            output as CFMutableData, UTType.png.identifier as CFString, 1, nil
        ) else { throw Failure.badFixture }
        CGImageDestinationAddImage(destination, image, nil)
        guard CGImageDestinationFinalize(destination) else { throw Failure.badFixture }
        return output as Data
    }

    /// A one-second 160x90 H.264 MP4: a real video the engine's
    /// sniff and size checks accept and the bubble can poster and
    /// play, small enough to keep inline.
    private static let mp4Base64 =
        "AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAAOzbW9vdgAAAGxtdmhkAAAAAAAAAAAA"
        + "AAAAAAAD6AAAA+gAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAA"
        + "AABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAt10cmFrAAAAXHRraGQAAAADAAAA"
        + "AAAAAAAAAAABAAAAAAAAA+gAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAA"
        + "AAAAAAAAAABAAAAAAKAAAABaAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAPoAAAIAAABAAAA"
        + "AAJVbWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAAoAAAAKABVxAAAAAAALWhkbHIAAAAAAAAAAHZp"
        + "ZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAACAG1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAA"
        + "ACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAcBzdGJsAAAAwHN0c2QAAAAAAAAA"
        + "AQAAALBhdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAKAAWgBIAAAASAAAAAAAAAABFUxhdmM2"
        + "Mi4yOC4xMDIgbGlieDI2NAAAAAAAAAAAAAAAGP//AAAANmF2Y0MBZAAK/+EAGWdkAAqs2UKN+TAR"
        + "AAADAAEAAAMAFA8SJZYBAAZo6+PLIsD9+PgAAAAAEHBhc3AAAAABAAAAAQAAABRidHJ0AAAAAAAA"
        + "G7AAAAAAAAAAGHN0dHMAAAAAAAAAAQAAAAoAAAQAAAAAFHN0c3MAAAAAAAAAAQAAAAEAAABgY3R0"
        + "cwAAAAAAAAAKAAAAAQAACAAAAAABAAAUAAAAAAEAAAgAAAAAAQAAAAAAAAABAAAEAAAAAAEAABQA"
        + "AAAAAQAACAAAAAABAAAAAAAAAAEAAAQAAAAAAQAACAAAAAAcc3RzYwAAAAAAAAABAAAAAQAAAAoA"
        + "AAABAAAAPHN0c3oAAAAAAAAAAAAAAAoAAALrAAAAEAAAAA0AAAANAAAADQAAABYAAAAPAAAADQAA"
        + "AA0AAAAVAAAAFHN0Y28AAAAAAAAAAQAAA+MAAABidWR0YQAAAFptZXRhAAAAAAAAACFoZGxyAAAA"
        + "AAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAAC1pbHN0AAAAJal0b28AAAAdZGF0YQAAAAEAAAAATGF2"
        + "ZjYyLjEyLjEwMgAAAAhmcmVlAAADfm1kYXQAAAKuBgX//6rcRem95tlIt5Ys2CDZI+7veDI2NCAt"
        + "IGNvcmUgMTY0IHIzMTA4IDMxZTE5ZjkgLSBILjI2NC9NUEVHLTQgQVZDIGNvZGVjIC0gQ29weWxl"
        + "ZnQgMjAwMy0yMDIzIC0gaHR0cDovL3d3dy52aWRlb2xhbi5vcmcveDI2NC5odG1sIC0gb3B0aW9u"
        + "czogY2FiYWM9MSByZWY9MyBkZWJsb2NrPTE6MDowIGFuYWx5c2U9MHgzOjB4MTEzIG1lPWhleCBz"
        + "dWJtZT03IHBzeT0xIHBzeV9yZD0xLjAwOjAuMDAgbWl4ZWRfcmVmPTEgbWVfcmFuZ2U9MTYgY2hy"
        + "b21hX21lPTEgdHJlbGxpcz0xIDh4OGRjdD0xIGNxbT0wIGRlYWR6b25lPTIxLDExIGZhc3RfcHNr"
        + "aXA9MSBjaHJvbWFfcXBfb2Zmc2V0PS0yIHRocmVhZHM9MyBsb29rYWhlYWRfdGhyZWFkcz0xIHNs"
        + "aWNlZF90aHJlYWRzPTAgbnI9MCBkZWNpbWF0ZT0xIGludGVybGFjZWQ9MCBibHVyYXlfY29tcGF0"
        + "PTAgY29uc3RyYWluZWRfaW50cmE9MCBiZnJhbWVzPTMgYl9weXJhbWlkPTIgYl9hZGFwdD0xIGJf"
        + "Ymlhcz0wIGRpcmVjdD0xIHdlaWdodGI9MSBvcGVuX2dvcD0wIHdlaWdodHA9MiBrZXlpbnQ9MjUw"
        + "IGtleWludF9taW49MTAgc2NlbmVjdXQ9NDAgaW50cmFfcmVmcmVzaD0wIHJjX2xvb2thaGVhZD00"
        + "MCByYz1jcmYgbWJ0cmVlPTEgY3JmPTIzLjAgcWNvbXA9MC42MCBxcG1pbj0wIHFwbWF4PTY5IHFw"
        + "c3RlcD00IGlwX3JhdGlvPTEuNDAgYXE9MToxLjAwAIAAAAA1ZYiEABH//ufj/AptfMRxOnYY+vfW"
        + "13Ki6NeHVxiFPILq7Y6o34d3DLU4FB9dgRIABewa+vEAAAAMQZokbEEP/qpVADxgAAAACUGeQniH"
        + "fwBoQQAAAAkBnmF0Q38AlIAAAAAJAZ5jakN/AJSBAAAAEkGaaEmoQWiZTAh3//6plgDmgQAAAAtB"
        + "noZFESw7/wBoQQAAAAkBnqV0Q38AlIEAAAAJAZ6nakN/AJSAAAAAEUGaqUmoQWyZTAhv//6nhAHH"

    /// The name as `X-Max-Filename` carries it: percent-encoded UTF-8
    /// (the engine's `decode_header_name`).
    private static func encodedName(_ name: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return name.addingPercentEncoding(withAllowedCharacters: allowed) ?? name
    }

    private func send(
        _ path: String,
        method: String,
        body: Data?,
        contentType: String?,
        headers: [String: String]
    ) async throws -> (Data, HTTPURLResponse) {
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        // Protected device routes refuse a request without the API version (426).
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        for (field, value) in headers {
            request.setValue(value, forHTTPHeaderField: field)
        }
        if let body {
            request.httpBody = body
            if let contentType {
                request.setValue(contentType, forHTTPHeaderField: "Content-Type")
            }
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw Failure.notHTTP
        }
        return (data, http)
    }

    private func check(_ response: HTTPURLResponse, data: Data) throws {
        guard (200..<300).contains(response.statusCode) else {
            throw Failure.unexpectedStatus(
                response.statusCode, String(data: data, encoding: .utf8) ?? ""
            )
        }
    }
}
