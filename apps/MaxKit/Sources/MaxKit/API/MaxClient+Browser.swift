import Foundation

private struct ImportChromeRequest: Encodable {
    var sourceProfile: String?

    enum CodingKeys: String, CodingKey {
        case sourceProfile = "source_profile"
    }
}

private struct SignInWindowRequest: Encodable {
    var url: String?
}

/// One file a sign-in import copied: its name and size, never contents.
public struct CopiedBrowserFile: Codable, Equatable, Sendable {
    public var name: String
    public var byteSize: Int

    enum CodingKeys: String, CodingKey {
        case name
        case byteSize = "byte_size"
    }
}

/// What importing the owner's Chrome sign-ins did.
///
/// `readableCookies` is how many cookies Max's Chrome could read back
/// from the profile after the copy — the check that ends the import.
/// Cookie values are never part of it. Only cookies are copied, never
/// local storage (docs/vault.md (c)).
public struct ChromeImportResult: Codable, Equatable, Sendable {
    public var sourceProfile: String
    public var readableCookies: Int
    public var copied: [CopiedBrowserFile]
    /// A staging folder the import could not remove, holding what Max's
    /// profile had before, for the owner to delete; nil normally.
    public var stagingLeft: String?

    enum CodingKeys: String, CodingKey {
        case sourceProfile = "source_profile"
        case readableCookies = "readable_cookies"
        case copied
        case stagingLeft = "staging_left"
    }
}

/// Whether the sign-in window's Chrome took Max's profile. `opened` is
/// false, with the named `reason` (`window_hold_timeout`), when the
/// engine's bounded wait for that Chrome to hold the profile ran out.
public struct SignInWindowResult: Codable, Equatable, Sendable {
    public var opened: Bool
    public var reason: String?
}

/// The owner-started browser profile routes of the engine contract:
/// `POST /v1/browser/import-chrome` and `POST /v1/browser/sign-in-window`,
/// behind the `chrome_sign_in_import` version feature. Both are listed in
/// `guarded-routes.json`: each method takes the engine's version answer
/// and sends nothing unless it lists the feature (task 526).
extension MaxClient {

    /// Copies the sign-ins of the owner's Chrome profile (the default
    /// profile when `sourceProfile` is nil) into Max's profile. The
    /// owner's Chrome must be quit; the engine answers 409 with its
    /// own reason while it runs, and 404 when the profile has no
    /// cookies to import. Throws `EngineCapabilityMissing` without a
    /// request when `engine` does not list `chrome_sign_in_import`.
    ///
    /// The timeout outlasts the engine's own bound: after the copy it
    /// counts the readable cookies for up to 120 seconds, a Keychain
    /// prompt waiting on the owner included
    /// (`COUNT_TIMEOUT_SECONDS` in `api/browser_profile.py`), so the
    /// URL loading default of 60 seconds would give up on an import
    /// the engine is still finishing — and the owner would be told it
    /// failed while the sign-ins in fact landed (task 715).
    public func importChromeSignIns(sourceProfile: String? = nil, engine: VersionOut)
        async throws -> ChromeImportResult
    {
        try engine.require(.chromeSignInImport)
        return try await perform(
            .post, path: "v1/browser/import-chrome",
            body: ImportChromeRequest(sourceProfile: sourceProfile), timeout: 150
        )
    }

    /// Opens Max's profile in an ordinary Chrome window — no automation
    /// switches — for the owner to sign in in; the runs' session uses
    /// that sign-in once the window is quit. `url` must be http(s).
    /// Throws `EngineCapabilityMissing` without a request when `engine`
    /// does not list `chrome_sign_in_import`.
    ///
    /// The same timeout as the import: starting that Chrome can wait
    /// on the owner at a Keychain prompt, and the route then waits
    /// for the window to hold the profile, so the URL loading
    /// default of 60 seconds is not the bound the engine works to
    /// (task 715).
    public func openSignInWindow(url: String? = nil, engine: VersionOut) async throws
        -> SignInWindowResult
    {
        try engine.require(.chromeSignInImport)
        return try await perform(
            .post, path: "v1/browser/sign-in-window", body: SignInWindowRequest(url: url),
            timeout: 150
        )
    }
}

/// The sentence the Browser pane shows when a profile call fails.
///
/// The engine's refusals carry their own reason ("quit Chrome before
/// importing sign-ins") in the `detail` object; that reason is the
/// useful word, so it is shown as the engine wrote it. Anything else
/// keeps the shared local-engine words.
public func browserProfileErrorText(for error: Error) -> String {
    if case .http(_, let body) = error as? MaxClientError,
        let detail = BrowserProfileFailure(wire: Data(body.utf8))
    {
        return detail.message
    }
    return localEngineErrorText(for: error)
}

/// One refused browser profile call, as the engine names it in its
/// `detail` object.
struct BrowserProfileFailure {
    let code: String
    let message: String

    init?(wire: Data) {
        struct Envelope: Decodable {
            struct Detail: Decodable {
                let code: String
                let error: String
            }
            let detail: Detail
        }
        guard let envelope = try? JSONDecoder().decode(Envelope.self, from: wire) else {
            return nil
        }
        code = envelope.detail.code
        message = envelope.detail.error
    }
}
