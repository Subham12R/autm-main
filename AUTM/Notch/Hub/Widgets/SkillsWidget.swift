import SwiftUI

/// Skills: teach Autm by showing it once. Record, do the thing, press Done; then run it by name.
struct SkillsWidget: View {
    let hub: HubModel
    @State private var name = ""

    var body: some View {
        let skills = hub.skills()
        HStack(alignment: .top, spacing: 14) {
            recorder
                .frame(width: 230)
            VStack(alignment: .leading, spacing: 6) {
                HubLabel(text: skills.isEmpty ? "Your skills" : "Your skills · \(skills.count)", symbol: "graduationcap.fill")
                if skills.isEmpty {
                    HubEmpty(symbol: "hand.point.up.left.fill",
                             text: "Nothing taught yet. Record a flow once, like sending the weekly report, and Autm repeats it when you ask")
                } else {
                    ScrollView(.vertical, showsIndicators: false) {
                        VStack(spacing: 6) {
                            ForEach(skills, id: \.name) { s in SkillRow(skill: s) { hub.runSkill(s) } }
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    private var recorder: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                RecordButton(recording: hub.learning) {
                    hub.learning ? hub.finishLearning() : hub.startLearning(name: name)
                    name = ""
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(hub.learning ? "Recording…" : "Teach a skill")
                        .font(.system(size: 15, weight: .semibold))
                        .tracking(-0.3)
                        .foregroundStyle(Glass.text)
                    Text(hub.learning ? "Do it once, then press stop" : "Show Autm once")
                        .font(.system(size: 11.5, weight: .medium))
                        .foregroundStyle(Glass.muted)
                }
            }
            HubField(placeholder: "Name it (optional)", symbol: "tag.fill", text: $name) {
                hub.startLearning(name: name)
                name = ""
            }
            .disabled(hub.learning || !hub.canSendTasks)
            Text("Or say “learn this”, then “done”. Clicks, typing and shortcuts are recorded; passwords never are.")
                .font(.system(size: 10.5))
                .foregroundStyle(Glass.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .glassCard(radius: 14)
    }
}

/// Big round record button: red dot, becomes a stop square while recording.
private struct RecordButton: View {
    let recording: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            ZStack {
                Circle().fill(.white.opacity(hovering ? 0.14 : 0.08))
                Circle().strokeBorder(.white.opacity(0.18), lineWidth: 1)
                RoundedRectangle(cornerRadius: recording ? 4 : 11, style: .continuous)
                    .fill(Color(red: 0.96, green: 0.25, blue: 0.32))
                    .frame(width: recording ? 16 : 22, height: recording ? 16 : 22)
                    .shadow(color: .red.opacity(0.5), radius: recording ? 6 : 3)
            }
            .frame(width: 44, height: 44)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.spring(duration: 0.3, bounce: 0.2), value: recording)
        .help(recording ? "Stop and learn it" : "Start recording")
    }
}

private struct SkillRow: View {
    let skill: SkillInfo
    let run: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(skill.name.prefix(1).uppercased() + skill.name.dropFirst())
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Glass.text)
                    .lineLimit(1)
                if let say = skill.triggers.first {
                    Text("Say “\(say)”")
                        .font(.system(size: 11))
                        .foregroundStyle(Glass.muted)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 6)
            HubIconButton(symbol: "play.fill", size: 10.5, filled: true, action: run)
                .help("Run it now")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .glassCard(radius: 10)
    }
}
