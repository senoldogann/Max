import Foundation

private struct DiagnosticExportRequest: Encodable {
    let reportID: UUID?
    let appVersion: String?
    let osVersion: String

    enum CodingKeys: String, CodingKey {
        case reportID = "report_id"
        case appVersion = "app_version"
        case osVersion = "os_version"
    }

    init(reportID: UUID?) {
        self.reportID = reportID
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        appVersion = version.flatMap { value in
            !value.isEmpty && value.utf8.count <= 64
                && value.utf8.allSatisfy { (48...57).contains($0) || $0 == 46 }
                ? value : nil
        }
        let os = ProcessInfo.processInfo.operatingSystemVersion
        osVersion = "\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)"
    }
}

extension MaxClient {
    /// Returns an opaque diagnostic ZIP. Nothing is written to disk or shared.
    public func exportDiagnostics(reportID: UUID? = nil, engine: VersionOut) async throws -> Data {
        try engine.require(.diagnosticsExport)
        let path = "v1/diagnostics/export"
        var request = try authorizedRequest(method: .post, path: path, query: [])
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/zip", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.timeoutInterval = Self.downloadTimeout
        request.httpBody = try JSONEncoder().encode(DiagnosticExportRequest(reportID: reportID))
        return try await send(request, path: path, mode: .diagnosticZIP)
    }
}

/// Close the transfer if the engine does not send exactly its promised archive.
enum DiagnosticArchiveBody {
    static let maximumLength = 16 * 1024 * 1024
    static let maximumErrorLength = 4096
    private static let localFileSignature: [UInt8] = [0x50, 0x4B, 0x03, 0x04]

    static func declaredLength(_ response: HTTPURLResponse) throws -> Int {
        let cacheControl = response.value(forHTTPHeaderField: "Cache-Control") ?? ""
        let encoding = response.value(forHTTPHeaderField: "Content-Encoding")?.lowercased()
        guard
            response.statusCode == 200,
            encoding == nil || encoding == "identity",
            response.mimeType?.lowercased() == "application/zip",
            cacheControl.split(separator: ",").contains(where: {
                $0.trimmingCharacters(in: .whitespaces).lowercased() == "no-store"
            }),
            let raw = response.value(forHTTPHeaderField: "Content-Length"),
            let count = Int(raw), (localFileSignature.count...maximumLength).contains(count)
        else { throw MaxClientError.invalidResponse }
        return count
    }

    static func collect<Bytes: AsyncSequence>(
        _ bytes: Bytes, limit: Int
    ) async throws -> Data where Bytes.Element == UInt8 {
        var result = Data()
        var chunk: [UInt8] = []
        chunk.reserveCapacity(min(limit, 16 * 1024))
        for try await byte in bytes {
            guard result.count + chunk.count < limit else { throw MaxClientError.invalidResponse }
            chunk.append(byte)
            if chunk.count == 16 * 1024 {
                result.append(contentsOf: chunk)
                chunk.removeAll(keepingCapacity: true)
            }
        }
        result.append(contentsOf: chunk)
        return result
    }

    static func requireArchive(_ body: Data, declaredLength: Int) throws {
        guard body.count == declaredLength, body.starts(with: localFileSignature) else {
            throw MaxClientError.invalidResponse
        }
    }
}
