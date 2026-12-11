import Foundation

/// The failure one transport error means when this iPhone cannot reach the
/// Mac over the tailnet, or nil when the error says something else.
///
/// The Mac's address is a MagicDNS name (`*.ts.net`), and that name has no
/// answer while Tailscale is off. The system then fails with "a server with
/// the specified hostname could not be found", which tells the owner
/// nothing they can act on, so those codes become one typed failure that
/// every screen can turn into "make sure Tailscale is on".
///
/// A name that does not resolve is a tailnet problem for any host: the
/// name has no answer on this device. A device with no network at all is
/// the same story only for a tailnet name, because such a name can never
/// resolve without Tailscale, while a plain host may just be offline.
public func tailnetUnreachableFailure(
    code: URLError.Code, host: String?
) -> MaxClientError? {
    switch code {
    case .cannotFindHost, .dnsLookupFailed:
        return .tailnetUnreachable
    case .notConnectedToInternet:
        return isTailnetHost(host) ? .tailnetUnreachable : nil
    default:
        return nil
    }
}

/// Whether a host is a tailnet MagicDNS name, so a network failure on it is
/// about Tailscale rather than about the internet.
public func isTailnetHost(_ host: String?) -> Bool {
    guard let host else { return false }
    // Host names are case-insensitive, so the suffix is compared lowercased.
    return host.lowercased().hasSuffix(".ts.net")
}

/// The words shown when the Mac's address does not resolve, from the MaxKit
/// `Connection` catalog. The heading belongs to the unseen-connection screen
/// the app builds; the body is also the failure's own description, so the
/// chat banner and every screen say the same thing.
public enum TailnetUnreachableCopy {
    /// The heading of the screen: "Can't reach your Mac".
    public static var title: LocalizedStringResource {
        LocalizedStringResource(
            "Can't reach your Mac", table: table,
            bundle: .atURL(Bundle.module.bundleURL)
        )
    }

    /// The sentence under the heading, and the reason a lost chat shows.
    public static var body: String {
        String(
            localized: "Make sure Tailscale is on on this iPhone, then try again.",
            table: table, bundle: .module
        )
    }

    /// The catalog this copy lives in, apart from the general MaxKit strings.
    private static let table = "Connection"
}
