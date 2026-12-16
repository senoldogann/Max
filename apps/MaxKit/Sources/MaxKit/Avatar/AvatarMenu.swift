import SwiftUI

/// The menu a tap on Max's avatar opens — the iPhone header avatar,
/// the Mac rail avatar — the same on both: open Soul and Memory, and
/// pick the disc behind the avatar. While approvals wait, the host
/// may also offer them here: the Mac rail avatar carries their badge,
/// so the menu it opens must reach them (task 854).
///
/// The background choices write the same per-device
/// `AppearanceSettingsStore` value Settings → Appearance writes, so the
/// header, the preview and both apps' chrome agree at once; the current
/// choice carries the picker's check. The labels reuse that screen's
/// strings ("Background color" and each choice's title).
///
/// There is no rename item: no engine endpoint or stored field holds
/// the assistant's name today ("Max" is written into the apps and the
/// prompt), so the first item is named for the Soul surface it opens,
/// where who Max is is edited, until a name field exists to write. The
/// host may also offer its profile from the same menu, so the avatar
/// keeps the destination its tap had before the menu.
public struct AvatarMenu<Content: View>: View {

    /// Opens the host's Soul surface (see the type note).
    let onEditName: () -> Void
    /// Opens the host's profile, where the avatar's tap used to go;
    /// nil where there is no profile to open (the Mac rail avatar,
    /// whose Soul and Memory item opens the inspector instead).
    let onOpenProfile: (() -> Void)?
    /// Opens the host's approvals; the host passes it only while
    /// approvals are pending, so the item shows only then (the Mac
    /// rail avatar, whose badge counts them). Nil elsewhere.
    let onOpenApprovals: (() -> Void)?
    @ViewBuilder let label: () -> Content

    @Environment(AppearanceSettingsStore.self) private var store: AppearanceSettingsStore?

    public init(
        onEditName: @escaping () -> Void,
        onOpenProfile: (() -> Void)? = nil,
        onOpenApprovals: (() -> Void)? = nil,
        @ViewBuilder label: @escaping () -> Content
    ) {
        self.onEditName = onEditName
        self.onOpenProfile = onOpenProfile
        self.onOpenApprovals = onOpenApprovals
        self.label = label
    }

    public var body: some View {
        Menu {
            if let onOpenApprovals {
                Button(action: onOpenApprovals) {
                    Label {
                        Text(localized("Approvals", table: "Navigation"))
                    } icon: {
                        MaxIcon.shieldCheck.image
                    }
                }
                .accessibilityIdentifier("avatar-menu-approvals")
            }
            Button(action: onEditName) {
                Label {
                    Text(localized("Soul and Memory", table: "Shared"))
                } icon: {
                    MaxIcon.pencil.image
                }
            }
            .accessibilityIdentifier("avatar-menu-soul-and-memory")
            Menu {
                Picker(selection: background) {
                    ForEach(AvatarBackgroundChoice.allCases, id: \.self) { choice in
                        Text(verbatim: choice.title)
                            .tag(choice)
                            .accessibilityIdentifier(
                                "avatar-menu-background-\(choice.rawValue)"
                            )
                    }
                } label: {
                    Text(localized("Background color", table: "Appearance"))
                }
                .pickerStyle(.inline)
            } label: {
                Label {
                    Text(localized("Background color", table: "Appearance"))
                } icon: {
                    MaxIcon.brush.image
                }
            }
            .accessibilityIdentifier("avatar-menu-background")
            if let onOpenProfile {
                Divider()
                Button(action: onOpenProfile) {
                    Label {
                        Text(localized("Open the profile", table: "Avatar"))
                    } icon: {
                        MaxIcon.fingerprint.image
                    }
                }
                .accessibilityIdentifier("avatar-menu-open-profile")
            }
        } label: {
            label()
        }
        .menuIndicator(.hidden)
        #if os(macOS)
        .menuStyle(.borderlessButton)
        .maxPointerCursor()
        #else
        .buttonStyle(.plain)
        #endif
    }

    /// The avatar background in effect; picking one persists it through
    /// the store, exactly as the Appearance screen's swatches do.
    private var background: Binding<AvatarBackgroundChoice> {
        Binding(
            get: { store?.settings.avatarBackground ?? .system },
            set: { if let store { store.settings.avatarBackground = $0 } }
        )
    }
}
