import SwiftUI

/// One permission: glass symbol tile, what it's for, and its live status or an Allow button.
struct PermissionRow: View {
    let permission: Permission
    let status: Permission.Status
    let onAllow: () -> Void

    var body: some View {
        HStack(spacing: 14) {
            GlassTile(size: 40) {
                Image(systemName: permission.symbol)
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(Theme.textPrimary)
            }

            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(permission.title)
                        .font(.system(.body, weight: .semibold))
                        .tracking(-0.25)
                        .foregroundStyle(Theme.textPrimary)
                    if !permission.isRequired {
                        Text("Optional")
                            .font(.system(.caption2, weight: .medium))
                            .foregroundStyle(Theme.textMuted)
                            .padding(.horizontal, 6).padding(.vertical, 1.5)
                            .background(Capsule().fill(.white.opacity(0.08)))
                    }
                }
                Text(permission.purpose)
                    .font(.system(.callout))
                    .tracking(-0.15)
                    .foregroundStyle(Theme.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: 12)

            Group {
                if status == .granted {
                    Label("Allowed", systemImage: "checkmark.circle.fill")
                        .font(.system(.callout, weight: .semibold))
                        .tracking(-0.15)
                        .foregroundStyle(Theme.granted)
                        .transition(.scale(scale: 0.8).combined(with: .opacity))
                } else {
                    Button(status == .denied ? "Open Settings" : "Allow", action: onAllow)
                        .buttonStyle(.rich(.light))
                        .transition(.opacity)
                }
            }
            .animation(Theme.open, value: status)
        }
        .padding(14)
        .background {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(.white.opacity(status == .granted ? 0.03 : 0.06))
                .strokeBorder(.white.opacity(0.08), lineWidth: 1)
        }
    }
}
