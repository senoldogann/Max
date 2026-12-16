import Foundation
#if os(iOS)
import CoreLocation
#endif

/// The phone's approximate location for one turn (task 460).
///
/// iPhone only: the Mac shows and controls the setting but attaches
/// nothing. Reduced accuracy is requested, and `TurnLocation` rounds to
/// two decimals, so a precise fix never leaves the phone. Any failure —
/// permission refused, no fix in time — answers nil and the message
/// sends without a location; location never blocks a send.
@MainActor
public final class TurnLocationProvider {
    public static let shared = TurnLocationProvider()

    #if os(iOS)
    private let manager = CLLocationManager()
    private var waiter: CheckedContinuation<TurnLocation?, Never>?
    #endif

    public init() {
        #if os(iOS)
        manager.desiredAccuracy = kCLLocationAccuracyReduced
        manager.delegate = delegate
        #endif
    }

    #if os(iOS)
    private lazy var delegate = Delegate { [weak self] location in
        self?.waiter?.resume(returning: location)
        self?.waiter = nil
    }
    #endif

    /// Asks for when-in-use permission, when the owner turns the
    /// setting on. A no-op on the Mac and once already decided.
    public func requestAuthorization() {
        #if os(iOS)
        if manager.authorizationStatus == .notDetermined {
            manager.requestWhenInUseAuthorization()
        }
        #endif
    }

    /// One approximate fix, or nil when not authorized or none arrives
    /// within a few seconds.
    public func current() async -> TurnLocation? {
        #if os(iOS)
        let status = manager.authorizationStatus
        guard status == .authorizedWhenInUse || status == .authorizedAlways,
              waiter == nil
        else { return nil }
        return await withCheckedContinuation { continuation in
            waiter = continuation
            manager.requestLocation()
            Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(3))
                self?.waiter?.resume(returning: nil)
                self?.waiter = nil
            }
        }
        #else
        return nil
        #endif
    }
}

#if os(iOS)
/// `CLLocationManager`'s delegate, forwarding one fix or failure.
private final class Delegate: NSObject, CLLocationManagerDelegate {
    private let finish: @MainActor (TurnLocation?) -> Void

    init(finish: @escaping @MainActor (TurnLocation?) -> Void) {
        self.finish = finish
    }

    func locationManager(
        _ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]
    ) {
        let fix = locations.last
        let location = fix.map {
            TurnLocation(
                latitude: $0.coordinate.latitude,
                longitude: $0.coordinate.longitude,
                accuracyM: $0.horizontalAccuracy >= 0 ? $0.horizontalAccuracy : nil
            )
        }
        let finish = finish
        Task { @MainActor in finish(location) }
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        let finish = finish
        Task { @MainActor in finish(nil) }
    }
}
#endif
