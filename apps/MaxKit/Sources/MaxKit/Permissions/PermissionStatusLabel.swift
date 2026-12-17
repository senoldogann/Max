import SwiftUI

/// A status at the end of a grant row in Settings and the welcome
/// window, on iPhone and Mac. A granted row shows only a green check:
/// the owner found a column of "Granted" capsules loud (2026-12-17),
/// and a check reads as done at a glance, as in System Settings. The
/// word stays the VoiceOver label. A row that still needs the owner
/// keeps its words, in secondary ink, after the state's dot (red when
/// refused), with no capsule, so the rows that need action stand out
/// against the calm ones.
public struct PermissionStatusLabel: View {
    private let presentation: PermissionStatusPresentation

    public init(presentation: PermissionStatusPresentation) {
        self.presentation = presentation
    }

    public var body: some View {
        Group {
            if presentation.dot == .statusGreen {
                MaxIcon.check.view(size: 18)
                    .foregroundStyle(MaxTheme.ColorToken.statusGreen.color)
                    .frame(minWidth: 24, minHeight: 24)
            } else {
                HStack(spacing: 6) {
                    if let dot = presentation.dot {
                        Circle()
                            .fill(dot.color)
                            .frame(width: 7, height: 7)
                    }
                    MaxTheme.verbatim(presentation.text, style: .caption, color: .textSecondary)
                        .lineLimit(1)
                        .fixedSize()
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: presentation.text))
    }
}
