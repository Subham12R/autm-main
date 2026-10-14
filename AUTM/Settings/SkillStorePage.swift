import SwiftUI

/// Settings › Skill Store: ready-made workflows (the backend's store/catalog.yaml) to add with one click,
/// for when you'd rather not teach your own. Goals run with Autopilot; routines run their steps in order.
struct SkillStorePage: View {
    @Bindable var model: SettingsModel
    @State private var category = "All"
    @State private var query = ""
    @State private var removing: StoreItem?

    private var items: [StoreItem] { model.info?.store ?? [] }

    private var categories: [String] {
        var seen: [String] = []
        for i in items where !seen.contains(i.category) { seen.append(i.category) }
        return ["All"] + seen
    }

    private var shown: [StoreItem] {
        let q = query.trimmingCharacters(in: .whitespaces)
        return items.filter { i in
            (category == "All" || i.category == category)
                && (q.isEmpty || i.name.localizedCaseInsensitiveContains(q) || i.description.localizedCaseInsensitiveContains(q)
                    || (i.apps ?? []).contains { $0.localizedCaseInsensitiveContains(q) })
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").font(.system(size: 11, weight: .semibold)).foregroundStyle(Glass.faint)
                TextField("Search the store", text: $query)
                    .textFieldStyle(.plain)
                    .font(.system(size: 12.5))
            }
            .padding(.horizontal, 10).frame(height: 30)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(.white.opacity(0.07)))
            .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).strokeBorder(.white.opacity(0.08), lineWidth: 1))

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(categories, id: \.self) { c in
                        let count = c == "All" ? items.count : items.filter { $0.category == c }.count
                        Button { category = c } label: {
                            HStack(spacing: 5) {
                                Text(c).font(.system(size: 12, weight: .semibold))
                                Text("\(count)").font(.system(size: 11, weight: .semibold).monospacedDigit()).opacity(0.6)
                            }
                            .foregroundStyle(category == c ? .white : Glass.muted)
                            .padding(.horizontal, 11).frame(height: 26)
                            .background(Capsule().fill(category == c ? Glass.accent.opacity(0.85) : .white.opacity(0.06)))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }

        if items.isEmpty {
            HStack(spacing: 10) {
                ProgressView().controlSize(.small)
                Text(model.info == nil ? "Waiting for Autm's backend…" : "The store is empty")
                    .font(.system(size: 12.5)).foregroundStyle(Glass.muted)
            }
            .frame(maxWidth: .infinity).padding(.vertical, 30).glassCard()
        } else {
            GlassSection(title: "\(shown.count) workflow\(shown.count == 1 ? "" : "s")",
                         footer: "Workflows that buy, book, order or send always stop for your OK in the notch before that last step. Added ones show in Skills & Autopilot, where you can delete them.") {
                ForEach(Array(shown.enumerated()), id: \.element.id) { i, item in
                    if i > 0 { RowDivider() }
                    StoreRow(item: item, busy: model.busy,
                             add: { model.perform(.installSkill, name: item.id) },
                             remove: { removing = item })
                }
            }
        }
        Color.clear.frame(height: 0)
            .onAppear { if model.info?.store == nil { model.refresh() } }
            .alert("Remove “\(removing?.name ?? "")”?", isPresented: Binding(get: { removing != nil },
                                                                           set: { if !$0 { removing = nil } })) {
                Button("Remove", role: .destructive) {
                    if let item = removing { model.perform(.deleteSkill, name: item.name) }
                }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("You can add it again any time.")
            }
    }
}

private struct StoreRow: View {
    let item: StoreItem
    let busy: Bool
    let add: () -> Void
    let remove: () -> Void

    static func color(_ category: String) -> Color {
        switch category {
        case "Rides": Color(red: 0.10, green: 0.10, blue: 0.12)
        case "Shopping": Color(red: 0.98, green: 0.58, blue: 0.10)
        case "Food": Color(red: 0.95, green: 0.33, blue: 0.25)
        case "Media": Color(red: 0.92, green: 0.20, blue: 0.24)
        case "Productivity": Color(red: 0.20, green: 0.52, blue: 0.98)
        case "Routines": Color(red: 0.52, green: 0.38, blue: 0.95)
        default: Color(red: 0.45, green: 0.47, blue: 0.52)
        }
    }

    /// "book an uber to {place}" -> "book an uber to …"
    private func spoken(_ trigger: String) -> String {
        trigger.replacingOccurrences(of: "\\{\\w+\\}", with: "…", options: .regularExpression)
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            SymbolTile(symbol: item.symbol ?? "sparkles", color: Self.color(item.category), size: 32)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(item.name)
                        .font(.system(size: 13.5, weight: .semibold)).tracking(-0.2)
                        .foregroundStyle(Glass.text)
                    Text(item.kind == "routine" ? "Routine" : "Autopilot")
                        .font(.system(size: 9.5, weight: .bold)).tracking(0.2)
                        .foregroundStyle(item.kind == "routine" ? Color(red: 0.70, green: 0.62, blue: 1.0) : Glass.amber)
                        .padding(.horizontal, 6).frame(height: 16)
                        .background(Capsule().fill((item.kind == "routine" ? Color(red: 0.52, green: 0.38, blue: 0.95) : Glass.amber).opacity(0.16)))
                }
                Text(item.description)
                    .font(.system(size: 12)).foregroundStyle(Glass.muted)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 6) {
                    ForEach(item.triggers.prefix(2), id: \.self) { StatusChip(text: "“\(spoken($0))”") }
                    if let apps = item.apps, !apps.isEmpty {
                        Text(apps.joined(separator: " · "))
                            .font(.system(size: 11, weight: .medium)).foregroundStyle(Glass.faint).lineLimit(1)
                    }
                }
                .padding(.top, 2)
            }
            Spacer(minLength: 8)
            if item.installed {
                Menu {
                    Button("Remove", role: .destructive, action: remove)
                } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "checkmark").font(.system(size: 10, weight: .heavy))
                        Text("Added").font(.system(size: 12, weight: .semibold))
                    }
                    .foregroundStyle(Glass.accent)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .help("Added. Click to remove")
            } else {
                Button("Add", action: add)
                    .buttonStyle(.rich(.emerald, size: .small))
                    .disabled(busy)
            }
        }
        .padding(14)
    }
}

/// Settings › Skills & Autopilot: Autopilot on or off, and what drives the mouse and keyboard.
struct AutopilotSection: View {
    @Bindable var model: SettingsModel

    var body: some View {
        let on = model.info?.autopilot ?? true
        let driver = model.info?.autopilotDriver ?? "autm"
        GlassSection(title: "Autopilot",
                     footer: "Autopilot does long tasks on screen (“book an Uber to the airport”, “order a phone case on Amazon”) by looking at the screen and reading each app's accessibility tree, one step at a time. What sees the screen is set in Models › Seeing. Paying, ordering, booking and sending always wait for your OK, and ⌥Esc stops it.") {
            GlassRow(title: "Use Autopilot for multi-step tasks", detail: "Also takes over when a step of a longer request doesn't work",
                     symbol: "steeringwheel") {
                Toggle("", isOn: Binding(get: { on }, set: { model.perform(.setAutopilot, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
                    .disabled(model.info == nil)
            }
            RowDivider()
            VStack(alignment: .leading, spacing: 10) {
                Text("Clicks and typing go through")
                    .font(.system(size: 12.5, weight: .semibold)).foregroundStyle(Glass.text)
                OptionCards(selection: Binding(get: { driver }, set: { model.perform(.setAutopilotDriver, name: $0) }), options: [
                    .init(value: "autm", title: "Autm", symbol: "shield.lefthalf.filled"),
                    .init(value: "mcp", title: "computer-use-mcp", symbol: "cursorarrow.click.2"),
                ])
                Text(driver == "mcp"
                     ? (model.info?.autopilotMcp ?? "computer-use-mcp (github.com/domdomegg/computer-use-mcp) runs with Node.js")
                       + ". Autm still asks before risky clicks and keys."
                     : "Autm's own controls: every click passes the safety gate, and typing stops if another app comes to the front.")
                    .font(.system(size: 11.5)).foregroundStyle(Glass.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(14)
            .opacity(on ? 1 : 0.45)
            .disabled(!on)
            RowDivider()
            GlassRow(title: "Do web tasks in a browser window", detail: "Autm's own Chrome profile: reads pages as text, keeps its own logins",
                     symbol: "globe") {
                Toggle("", isOn: Binding(get: { model.info?.browserTool ?? true }, set: { model.perform(.setBrowserTool, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
            }
            RowDivider()
            GlassRow(title: "Use my Chrome for signed-in sites",
                     detail: "Off: Autm never touches your own browser. On: start Chrome with remote debugging (port 9222)",
                     symbol: "person.badge.key") {
                Toggle("", isOn: Binding(get: { model.info?.browserCdp ?? false }, set: { model.perform(.setBrowserCdp, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
            }
            .opacity(model.info?.browserTool ?? true ? 1 : 0.45)
            .disabled(!(model.info?.browserTool ?? true))
            RowDivider()
            GlassRow(title: "Look up live answers online",
                     detail: "Exchange rates, crypto prices and news: only the question is sent. Off: answers come from this Mac only",
                     symbol: "dollarsign.arrow.circlepath") {
                Toggle("", isOn: Binding(get: { model.info?.liveAnswers ?? true }, set: { model.perform(.setLiveAnswers, value: $0) }))
                    .toggleStyle(GlassToggleStyle())
            }
        }
    }
}
