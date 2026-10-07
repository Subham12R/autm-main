import SwiftUI

/// Ask Autm: chat in the notch. Questions are answered by Gemma on this Mac; anything that's an
/// action ("set a timer", "message mom") runs as a task and its result comes back here.
struct AskWidget: View {
    let state: NotchState
    let hub: HubModel
    @State private var draft = ""

    private static let suggestions = [
        "What's the weather", "Show my AI usage", "Set a timer for 5 minutes", "Explain what a notch is",
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if hub.chat.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Ask anything, or tell Autm what to do.")
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(Glass.muted)
                    ChipFlow(spacing: 6) {                     // wraps instead of cutting "Set a timer for 5 mi…"
                        ForEach(Self.suggestions, id: \.self) { s in
                            Button(s) { hub.ask(s) }
                                .buttonStyle(.rich(.zinc, size: .small))
                                .lineLimit(1)
                                .disabled(!hub.canSendTasks)
                        }
                    }
                }
                .frame(maxHeight: .infinity, alignment: .topLeading)
            } else {
                ScrollViewReader { proxy in
                    ScrollView(.vertical, showsIndicators: false) {
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(hub.chat) { line in
                                Bubble(line: line).id(line.id)
                            }
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .onChange(of: hub.chat.last?.id) { _, id in
                        if let id { withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(id, anchor: .bottom) } }
                    }
                    .onAppear { if let id = hub.chat.last?.id { proxy.scrollTo(id, anchor: .bottom) } }
                }
            }
            HStack(spacing: 8) {
                HubField(placeholder: hub.canSendTasks ? "Ask Autm…" : "Autm is waking up…",
                         symbol: "sparkles", text: $draft) {
                    hub.ask(draft)
                    draft = ""
                }
                .disabled(!hub.canSendTasks)
                if !hub.chat.isEmpty {
                    HubIconButton(symbol: "trash", size: 11) { hub.clearChat() }
                        .help("Clear the chat")
                }
            }
        }
    }
}

private struct Bubble: View {
    let line: ChatLine

    var body: some View {
        HStack {
            if line.fromUser { Spacer(minLength: 60) }
            Group {
                if line.pending {
                    ThinkingText(base: line.text, animated: true)
                } else {
                    Text(line.text).textSelection(.enabled)
                }
            }
            .font(.system(size: 12.5, weight: .medium))
            .foregroundStyle(line.fromUser ? .white : line.failed ? Glass.rose : Glass.text)
            .padding(.horizontal, 11)
            .padding(.vertical, 7)
            .background {
                let shape = RoundedRectangle(cornerRadius: 12, style: .continuous)
                if line.fromUser {
                    shape.fill(LinearGradient(colors: [Glass.accent, Glass.accentDeep], startPoint: .top, endPoint: .bottom))
                } else {
                    shape.fill(.white.opacity(0.08)).overlay(shape.strokeBorder(.white.opacity(0.08), lineWidth: 1))
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            if !line.fromUser { Spacer(minLength: 60) }
        }
    }
}
