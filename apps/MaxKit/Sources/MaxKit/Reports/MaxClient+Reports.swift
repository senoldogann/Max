import Foundation

extension MaxClient {
    /// Submits one problem report: `PUT /v1/reports/{id}` through the
    /// one transport path, so the call carries the device token, the
    /// API version header and a diagnostics `http` event like every
    /// other call.
    ///
    /// Any 2xx is success: 201 for a new report, 200 for an identical
    /// retry, which is what makes the outbox's resend safe. The answer
    /// body only repeats the id, so it is not decoded; a non-2xx
    /// throws `MaxClientError` with the status, and a transport
    /// failure throws the `URLError`, for the outbox's decision table.
    func submitProblemReport(_ report: ProblemReport) async throws {
        try await performVoid(
            .put,
            path: "v1/reports/\(report.id.uuidString.lowercased())",
            body: report
        )
    }
}
