import AppKit
import Carbon.HIToolbox
import MaxKit

/// Carbon's identifier for this app's one hot key.
private nonisolated let quickAskHotKeySignature: OSType = 0x4D41_5851  // 'MAXQ'
private nonisolated let quickAskHotKeyIdentifier: UInt32 = 1

/// Registers the quick-ask shortcut with the system, so it opens the panel
/// while another app is frontmost.
///
/// Carbon is the one API that takes a key from every app without a privacy
/// grant: a registered hot key needs no Accessibility or Input Monitoring
/// permission, and macOS refuses a combination another app already holds
/// instead of swallowing it. The registration and its event handler are
/// removed together, so a change of shortcut never leaves a second handler
/// behind.
@MainActor
final class GlobalHotKey {
    private var hotKeyRef: EventHotKeyRef?
    private var handlerRef: EventHandlerRef?
    /// The action the handler calls, kept alive for as long as the handler is.
    private var target: QuickAskHotKeyTarget?

    /// True while a shortcut is registered.
    var isInstalled: Bool {
        hotKeyRef != nil && handlerRef != nil
    }

    /// Registers `shortcut` for every app on this Mac.
    ///
    /// Returns false when macOS refuses the combination, which it does when
    /// another app already holds it. Any earlier registration is removed
    /// first, so this call is also how the owner changes the shortcut.
    @discardableResult
    func install(
        _ shortcut: QuickAskShortcut, action: @escaping @MainActor @Sendable () -> Void
    ) -> Bool {
        uninstall()
        let target = QuickAskHotKeyTarget(action: action)
        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)
        )
        var handlerRef: EventHandlerRef?
        let handlerStatus = InstallEventHandler(
            GetApplicationEventTarget(),
            quickAskHotKeyHandler,
            1,
            &eventType,
            Unmanaged.passUnretained(target).toOpaque(),
            &handlerRef
        )
        guard handlerStatus == noErr, let handlerRef else {
            return false
        }
        var hotKeyRef: EventHotKeyRef?
        let hotKeyStatus = RegisterEventHotKey(
            shortcut.keyCode,
            carbonModifiers(shortcut.modifiers),
            EventHotKeyID(signature: quickAskHotKeySignature, id: quickAskHotKeyIdentifier),
            GetApplicationEventTarget(),
            0,
            &hotKeyRef
        )
        guard hotKeyStatus == noErr, let hotKeyRef else {
            RemoveEventHandler(handlerRef)
            return false
        }
        self.handlerRef = handlerRef
        self.hotKeyRef = hotKeyRef
        self.target = target
        return true
    }

    /// Removes the registration and its handler. Calling it twice is safe.
    func uninstall() {
        if let hotKeyRef {
            UnregisterEventHotKey(hotKeyRef)
            self.hotKeyRef = nil
        }
        if let handlerRef {
            RemoveEventHandler(handlerRef)
            self.handlerRef = nil
        }
        target = nil
    }

    /// The Carbon modifier bits for the shortcut's modifiers.
    private func carbonModifiers(_ modifiers: QuickAskShortcut.Modifiers) -> UInt32 {
        var value: UInt32 = 0
        if modifiers.contains(.command) { value |= UInt32(cmdKey) }
        if modifiers.contains(.shift) { value |= UInt32(shiftKey) }
        if modifiers.contains(.option) { value |= UInt32(optionKey) }
        if modifiers.contains(.control) { value |= UInt32(controlKey) }
        return value
    }
}

/// Carbon's key handler: one C function (nonisolated, because a C function
/// pointer cannot carry the app's default main-actor isolation), which finds the action through the
/// pointer it was installed with.
private nonisolated func quickAskHotKeyHandler(
    _ callRef: EventHandlerCallRef?, _ event: EventRef?, _ userData: UnsafeMutableRawPointer?
) -> OSStatus {
    guard let event, let userData else { return OSStatus(eventNotHandledErr) }
    var identifier = EventHotKeyID()
    let status = GetEventParameter(
        event,
        EventParamName(kEventParamDirectObject),
        EventParamType(typeEventHotKeyID),
        nil,
        MemoryLayout<EventHotKeyID>.size,
        nil,
        &identifier
    )
    guard status == noErr,
        identifier.signature == quickAskHotKeySignature,
        identifier.id == quickAskHotKeyIdentifier
    else {
        return OSStatus(eventNotHandledErr)
    }
    Unmanaged<QuickAskHotKeyTarget>.fromOpaque(userData).takeUnretainedValue().fire()
    return noErr
}

/// Holds the action a registered hot key calls.
///
/// Carbon calls a plain C function on the main thread; this object carries
/// the main-actor action across that boundary and does nothing else.
nonisolated final class QuickAskHotKeyTarget: @unchecked Sendable {
    private let action: @MainActor @Sendable () -> Void

    init(action: @escaping @MainActor @Sendable () -> Void) {
        self.action = action
    }

    /// Runs the action on the main actor, whichever thread Carbon called on.
    func fire() {
        let action = self.action
        if Thread.isMainThread {
            MainActor.assumeIsolated { action() }
        } else {
            DispatchQueue.main.async {
                MainActor.assumeIsolated { action() }
            }
        }
    }
}
