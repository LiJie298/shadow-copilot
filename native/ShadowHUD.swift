import AppKit
import CoreGraphics
import Foundation
import SwiftUI

/// Native macOS Liquid Glass Click-Triggered Floating HUD for Shadow Copilot.
///
/// Features:
/// - 99% click-through floating pill & expanded card with dark Liquid Glass continuous corners
/// - 84px unclipped click-origin liquid ripple wave on every intentional click
/// - Double-tap Option (⌥⌥) interactive select mode with ↑↓ / 1-3 navigation
/// - Enter copies selected option, collapses HUD, and restores focus to your previous app
/// - ⌘↩ / A / "Let AI Do It" delegates deep reasoning tasks to any configured LLM or Agent

// MARK: - Data Models

struct HUDOptionItem: Codable, Equatable, Identifiable {
    var id: String { "\(title)|\(copy_text.prefix(24))" }
    var title: String
    var copy_text: String
}

struct HUDAdvice: Codable, Equatable {
    var ts: Double?
    var context_id: String?
    var show: Bool?
    var p0_shield: Bool?
    var source: String?
    var provider_label: String?
    var model: String?
    var kind: String?
    var task_label: String?
    var suggestion: String?
    var options: [HUDOptionItem]?
    var todo_text: String?
    var calendar_title: String?
    var ai_action_label: String?
    var ai_task_prompt: String?
    var matched_note_title: String?
    var matched_note_path: String?
    var ttl_seconds: Double?

    var selectableItems: [HUDOptionItem] {
        if let opts = options, !opts.isEmpty {
            return Array(opts.prefix(3))
        }
        if let text = suggestion, !text.isEmpty {
            return [HUDOptionItem(title: task_label ?? "Suggestion", copy_text: text)]
        }
        return []
    }
}

struct HUDCursorPayload: Codable {
    let ts: Double
    let trigger: String
    let force: Bool
    let mx: Double
    let my: Double
    let norm_x: Double
    let norm_y: Double
    let crop: String
    let focus_crop: String
    let mouse_display_id: UInt32
    let app_name: String
    let window_title: String
    let bundle_id: String
}

struct HUDControlState: Codable {
    var mute_until_ts: Double
    var dismissed_context_ids: [String]
}

struct HUDDelegateRequest: Codable {
    let ts: Double
    let task_label: String
    let suggestion: String
    let selected_option: String
    let ai_task_prompt: String
    let app_name: String
    let context_id: String
}

struct RuntimeConfig: Codable {
    var cli_path: String?
    var obsidian_vault: String?
    var shadow_subdir: String?
    var provider_label: String?
}

struct AIHeartbeat: Codable {
    var ts: Double?
    var provider: String?
    var provider_label: String?
    var model: String?
}

// MARK: - Dynamic Runtime Paths (Zero Hardcoded User Paths)

enum ShadowPaths {
    static let home: URL = {
        if let env = ProcessInfo.processInfo.environment["SHADOW_COPILOT_HOME"], !env.isEmpty {
            return URL(fileURLWithPath: env)
        }
        return FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".shadow_copilot")
    }()

    static let cacheDir = home.appendingPathComponent("cache")
    static let outputsDir = home.appendingPathComponent("outputs")
    static let runtimeFile = home.appendingPathComponent("runtime.json")
    static let cursorFile = cacheDir.appendingPathComponent("hud_cursor.json")
    static let contextFile = cacheDir.appendingPathComponent("hud_context.json")
    static let adviceFile = cacheDir.appendingPathComponent("hud_advice.json")
    static let controlFile = cacheDir.appendingPathComponent("hud_control.json")
    static let aiAliveFile = cacheDir.appendingPathComponent("hud_ai_alive.json")
    static let delegateFile = cacheDir.appendingPathComponent("hud_ai_delegate.json")

    static func loadRuntime() -> RuntimeConfig {
        guard let data = try? Data(contentsOf: runtimeFile),
              let cfg = try? JSONDecoder().decode(RuntimeConfig.self, from: data) else {
            return RuntimeConfig()
        }
        return cfg
    }

    static func resolveCLIPath() -> String {
        if let path = loadRuntime().cli_path, !path.isEmpty, FileManager.default.isExecutableFile(atPath: path) {
            return path
        }
        for candidate in [
            "/usr/local/bin/shadow-copilot",
            "/opt/homebrew/bin/shadow-copilot",
            FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".local/bin/shadow-copilot").path
        ] {
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return ""
    }

    static func atomicWrite<T: Encodable>(_ value: T, to url: URL) {
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .withoutEscapingSlashes]
        guard let data = try? enc.encode(value) else { return }
        let tmp = url.appendingPathExtension("tmp")
        try? data.write(to: tmp, options: .atomic)
        _ = try? FileManager.default.replaceItemAt(url, withItemAt: tmp)
    }
}

// MARK: - Observable ViewModel

@MainActor
final class HUDViewModel: ObservableObject {
    @Published var isExpanded: Bool = false
    @Published var isHidden: Bool = false
    @Published var isSelectMode: Bool = false
    @Published var selectedIndex: Int = 0
    @Published var isAnalyzing: Bool = false
    @Published var clickRippleCount: Int = 0
    @Published var isP0Shield: Bool = false
    @Published var muteUntil: Date? = nil
    @Published var advice: HUDAdvice? = nil
    @Published var toastMessage: String = ""
    @Published var currentAppLabel: String = ""

    var dismissedIds: [String] = []
    var expandedAt: Date? = nil
    var lastAdviceTS: Double = 0
    var onLayoutChange: (() -> Void)?
    var onExitSelectMode: (() -> Void)?

    var isMuted: Bool {
        if let until = muteUntil {
            return until > Date()
        }
        return false
    }

    init() {
        loadControlState()
    }

    func loadControlState() {
        guard let data = try? Data(contentsOf: ShadowPaths.controlFile),
              let st = try? JSONDecoder().decode(HUDControlState.self, from: data) else { return }
        if st.mute_until_ts > Date().timeIntervalSince1970 {
            muteUntil = Date(timeIntervalSince1970: st.mute_until_ts)
        }
        dismissedIds = Array(st.dismissed_context_ids.suffix(50))
    }

    func saveControlState() {
        let st = HUDControlState(
            mute_until_ts: muteUntil?.timeIntervalSince1970 ?? 0,
            dismissed_context_ids: Array(dismissedIds.suffix(50))
        )
        ShadowPaths.atomicWrite(st, to: ShadowPaths.controlFile)
    }

    func applyAdvice(_ incoming: HUDAdvice) {
        let ts = incoming.ts ?? 0
        guard ts > lastAdviceTS else { return }
        lastAdviceTS = ts

        if incoming.p0_shield == true {
            isP0Shield = true
            isAnalyzing = false
            collapse(dismissCurrent: false)
            return
        }
        isP0Shield = false
        isAnalyzing = false

        guard !isMuted, !isHidden else { return }
        guard incoming.show == true, !incoming.selectableItems.isEmpty else {
            return
        }
        if let cid = incoming.context_id, !cid.isEmpty, dismissedIds.contains(cid) {
            return
        }
        if Date().timeIntervalSince1970 - ts > 120 {
            return
        }
        if isSelectMode {
            return
        }

        advice = incoming
        selectedIndex = 0
        isExpanded = true
        expandedAt = Date()
        onLayoutChange?()
    }

    func moveSelection(delta: Int) {
        let count = advice?.selectableItems.count ?? 0
        guard count > 0 else { return }
        selectedIndex = (selectedIndex + delta + count) % count
    }

    func selectItem(at index: Int) {
        let count = advice?.selectableItems.count ?? 0
        guard index >= 0, index < count else { return }
        selectedIndex = index
    }

    func copySelectedAndExit() {
        let items = advice?.selectableItems ?? []
        guard !items.isEmpty else {
            exitSelectMode(collapseCard: true)
            return
        }
        let idx = max(0, min(selectedIndex, items.count - 1))
        let textToCopy = items[idx].copy_text
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(textToCopy, forType: .string)

        exitSelectMode(collapseCard: true)
        showToast("✓ Copied")
    }

    func exitSelectMode(collapseCard: Bool) {
        isSelectMode = false
        if collapseCard {
            isExpanded = false
            expandedAt = nil
        }
        onExitSelectMode?()
        onLayoutChange?()
    }

    func collapse(dismissCurrent: Bool = false) {
        if dismissCurrent, let cid = advice?.context_id, !cid.isEmpty {
            if !dismissedIds.contains(cid) {
                dismissedIds.append(cid)
            }
            saveControlState()
        }
        let wasSelecting = isSelectMode
        isSelectMode = false
        isExpanded = false
        expandedAt = nil
        if wasSelecting {
            onExitSelectMode?()
        }
        onLayoutChange?()
    }

    func muteFor30Minutes() {
        muteUntil = Date().addingTimeInterval(30 * 60)
        saveControlState()
        exitSelectMode(collapseCard: true)
        showToast("Muted 30m")
    }

    func unmute() {
        muteUntil = nil
        saveControlState()
        onLayoutChange?()
    }

    func showToast(_ msg: String) {
        toastMessage = msg
        onLayoutChange?()
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 1_900_000_000)
            if self.toastMessage == msg {
                self.toastMessage = ""
                self.onLayoutChange?()
            }
        }
    }

    func addTodoAction() {
        let items = advice?.selectableItems ?? []
        let chosen = (selectedIndex < items.count) ? items[selectedIndex].copy_text : ""
        let taskText = (advice?.todo_text?.isEmpty == false ? advice?.todo_text : nil)
            ?? (chosen.isEmpty ? advice?.suggestion : chosen)
            ?? advice?.task_label ?? ""
        guard !taskText.isEmpty else { return }
        exitSelectMode(collapseCard: true)
        runShadowCLI(["add-todo", "--task", taskText]) { [weak self] ok in
            Task { @MainActor in
                self?.showToast(ok ? "✓ Saved Todo" : "Todo Failed")
            }
        }
    }

    func addCalendarAction() {
        let title = (advice?.calendar_title?.isEmpty == false ? advice?.calendar_title : advice?.task_label) ?? "Shadow Reminder"
        let notes = advice?.suggestion ?? ""
        let start = Date().addingTimeInterval(3600)
        let end = start.addingTimeInterval(1800)
        let iso = ISO8601DateFormatter()
        iso.timeZone = TimeZone.current
        iso.formatOptions = [.withInternetDateTime]

        exitSelectMode(collapseCard: true)
        runShadowCLI([
            "calendar-add",
            "--title", title,
            "--start", iso.string(from: start),
            "--end", iso.string(from: end),
            "--alert-minutes", "15",
            "--notes", notes
        ]) { [weak self] ok in
            Task { @MainActor in
                self?.showToast(ok ? "✓ Calendar Added" : "Calendar Failed")
            }
        }
    }

    func delegateToAIAction() {
        let items = advice?.selectableItems ?? []
        let chosen = (selectedIndex >= 0 && selectedIndex < items.count) ? items[selectedIndex].copy_text : ""
        let req = HUDDelegateRequest(
            ts: Date().timeIntervalSince1970,
            task_label: advice?.task_label ?? (currentAppLabel.isEmpty ? "Current Task" : currentAppLabel),
            suggestion: advice?.suggestion ?? "",
            selected_option: chosen,
            ai_task_prompt: advice?.ai_task_prompt ?? "",
            app_name: currentAppLabel,
            context_id: advice?.context_id ?? ""
        )
        ShadowPaths.atomicWrite(req, to: ShadowPaths.delegateFile)
        exitSelectMode(collapseCard: true)
        showToast("⚡ Delegated to AI")
    }

    private func runShadowCLI(_ args: [String], completion: @escaping @Sendable (Bool) -> Void) {
        let cliPath = ShadowPaths.resolveCLIPath()
        guard !cliPath.isEmpty else {
            completion(false)
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: cliPath)
            proc.arguments = args
            proc.standardOutput = Pipe()
            proc.standardError = Pipe()
            do {
                try proc.run()
                proc.waitUntilExit()
                completion(proc.terminationStatus == 0)
            } catch {
                completion(false)
            }
        }
    }
}

// MARK: - Apple Liquid Glass Background (Zero Rectangular Halo)

struct LiquidGlassBackground: NSViewRepresentable {
    var cornerRadius: CGFloat = 18

    private static func makeRoundedMask(size: CGSize, radius: CGFloat) -> NSImage {
        let w = max(size.width, radius * 2 + 2)
        let h = max(size.height, radius * 2 + 2)
        let img = NSImage(size: NSSize(width: w, height: h), flipped: false) { rect in
            let path = NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)
            NSColor.black.setFill()
            path.fill()
            return true
        }
        img.capInsets = NSEdgeInsets(top: radius, left: radius, bottom: radius, right: radius)
        img.resizingMode = .stretch
        return img
    }

    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.appearance = NSAppearance(named: .darkAqua)
        v.material = .hudWindow
        v.blendingMode = .behindWindow
        v.state = .active
        v.wantsLayer = true
        v.layer?.cornerRadius = cornerRadius
        v.layer?.cornerCurve = .continuous
        v.layer?.masksToBounds = true
        v.maskImage = Self.makeRoundedMask(size: CGSize(width: cornerRadius * 2 + 12, height: cornerRadius * 2 + 12), radius: cornerRadius)
        return v
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.appearance = NSAppearance(named: .darkAqua)
        nsView.material = .hudWindow
        nsView.layer?.cornerRadius = cornerRadius
        nsView.layer?.cornerCurve = .continuous
        nsView.maskImage = Self.makeRoundedMask(size: CGSize(width: cornerRadius * 2 + 12, height: cornerRadius * 2 + 12), radius: cornerRadius)
    }
}

// MARK: - Large Click-Origin Liquid Ripple Overlay (84px Unclipped Wave)

struct ClickWaveCanvas: View {
    @State private var ring1Scale: CGFloat = 0.18
    @State private var ring1Opacity: Double = 0.95
    @State private var ring2Scale: CGFloat = 0.15
    @State private var ring2Opacity: Double = 0.0
    @State private var coreOpacity: Double = 0.75

    var body: some View {
        ZStack {
            Circle()
                .fill(
                    RadialGradient(
                        colors: [Color.cyan.opacity(0.32 * coreOpacity), Color.clear],
                        center: .center,
                        startRadius: 2,
                        endRadius: 34
                    )
                )
                .frame(width: 68, height: 68)

            Circle()
                .stroke(
                    LinearGradient(
                        colors: [Color.cyan.opacity(ring1Opacity), Color(red: 0.42, green: 0.62, blue: 1.0).opacity(ring1Opacity)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 2.6
                )
                .frame(width: 82, height: 82)
                .scaleEffect(ring1Scale)

            Circle()
                .stroke(Color.cyan.opacity(ring2Opacity), lineWidth: 1.8)
                .frame(width: 82, height: 82)
                .scaleEffect(ring2Scale)
        }
        .frame(width: 96, height: 96)
        .onAppear {
            withAnimation(.easeOut(duration: 0.65)) {
                ring1Scale = 1.0
                ring1Opacity = 0.0
                coreOpacity = 0.0
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                ring2Opacity = 0.85
                withAnimation(.easeOut(duration: 0.68)) {
                    ring2Scale = 1.08
                    ring2Opacity = 0.0
                }
            }
        }
    }
}

@MainActor
final class ClickRippleEffect {
    private static var activePanels: [NSPanel] = []

    static func show(at point: NSPoint) {
        let size: CGFloat = 96
        let rect = NSRect(x: point.x - size / 2, y: point.y - size / 2, width: size, height: size)
        let win = NSPanel(
            contentRect: rect,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        win.level = .screenSaver
        win.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        win.isOpaque = false
        win.backgroundColor = .clear
        win.hasShadow = false
        win.ignoresMouseEvents = true

        let host = NSHostingView(rootView: ClickWaveCanvas())
        host.wantsLayer = true
        host.layer?.backgroundColor = NSColor.clear.cgColor
        win.contentView = host
        win.orderFrontRegardless()
        activePanels.append(win)

        DispatchQueue.main.asyncAfter(deadline: .now() + 0.85) {
            win.orderOut(nil)
            activePanels.removeAll { $0 === win }
        }
    }
}

// MARK: - Click Ripple Effect Dot (Inside HUD)

struct ClickRippleDot: View {
    let color: Color
    let pulseID: Int
    @State private var ring1Scale: CGFloat = 0.6
    @State private var ring1Opacity: Double = 0.0
    @State private var ring2Scale: CGFloat = 0.6
    @State private var ring2Opacity: Double = 0.0

    var body: some View {
        ZStack {
            Circle()
                .stroke(Color.cyan.opacity(ring1Opacity), lineWidth: 1.5)
                .frame(width: 14, height: 14)
                .scaleEffect(ring1Scale)

            Circle()
                .stroke(Color(red: 0.45, green: 0.72, blue: 1.0).opacity(ring2Opacity), lineWidth: 1.1)
                .frame(width: 14, height: 14)
                .scaleEffect(ring2Scale)

            Circle()
                .fill(color)
                .frame(width: 7, height: 7)
                .shadow(color: color.opacity(0.85), radius: 4)
        }
        .frame(width: 16, height: 16)
        .onChange(of: pulseID) {
            triggerRipple()
        }
    }

    private func triggerRipple() {
        ring1Scale = 0.55
        ring1Opacity = 0.95
        ring2Scale = 0.55
        ring2Opacity = 0.0
        withAnimation(.easeOut(duration: 0.65)) {
            ring1Scale = 2.15
            ring1Opacity = 0.0
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.14) {
            ring2Scale = 0.55
            ring2Opacity = 0.85
            withAnimation(.easeOut(duration: 0.72)) {
                ring2Scale = 2.35
                ring2Opacity = 0.0
            }
        }
    }
}

// MARK: - SwiftUI HUD Views

struct HUDContentView: View {
    @ObservedObject var vm: HUDViewModel

    private var accentColor: Color {
        switch vm.advice?.kind ?? "insight" {
        case "warning": return Color(red: 0.96, green: 0.65, blue: 0.14)
        case "memory": return Color(red: 0.20, green: 0.83, blue: 0.60)
        case "reminder": return Color(red: 0.22, green: 0.74, blue: 0.97)
        default: return Color(red: 0.51, green: 0.55, blue: 0.97)
        }
    }

    private var badgeText: String {
        switch vm.advice?.kind ?? "insight" {
        case "warning": return "Caution"
        case "memory": return "Memory"
        case "reminder": return "Schedule"
        default: return "Copilot"
        }
    }

    var body: some View {
        Group {
            if vm.isExpanded, let adv = vm.advice {
                expandedCard(adv)
            } else {
                compactPill
            }
        }
        .animation(.spring(response: 0.26, dampingFraction: 0.86), value: vm.isExpanded)
        .animation(.easeInOut(duration: 0.15), value: vm.isSelectMode)
    }

    private var compactPill: some View {
        let shape = RoundedRectangle(cornerRadius: 14, style: .continuous)
        let labelText: String? = {
            if vm.isP0Shield { return "Privacy Shield" }
            if vm.isMuted { return "Muted" }
            if !vm.toastMessage.isEmpty { return vm.toastMessage }
            if vm.isAnalyzing { return "Reading click…" }
            return nil
        }()
        let labelColor: Color = {
            if vm.isP0Shield { return .white.opacity(0.84) }
            if vm.isMuted { return .white.opacity(0.72) }
            if !vm.toastMessage.isEmpty { return Color(red: 0.35, green: 0.96, blue: 0.72) }
            return Color.cyan
        }()

        return HStack(spacing: 5) {
            ClickRippleDot(color: pillDotColor, pulseID: vm.clickRippleCount)

            if let text = labelText {
                Text(text)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundColor(labelColor)
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: true)
            } else {
                Text("✦")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundColor(.white.opacity(0.95))
                    .fixedSize(horizontal: true, vertical: true)
            }
        }
        .padding(.horizontal, labelText != nil ? 11 : 7)
        .frame(height: 28)
        .fixedSize(horizontal: true, vertical: true)
        .background(
            ZStack {
                LiquidGlassBackground(cornerRadius: 14)
                Color(red: 0.07, green: 0.08, blue: 0.12).opacity(0.48)
            }
        )
        .clipShape(shape)
        .overlay(
            shape.strokeBorder(
                LinearGradient(
                    colors: [
                        vm.isAnalyzing ? Color.cyan.opacity(0.75) : Color.white.opacity(0.36),
                        Color.white.opacity(0.10)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                ),
                lineWidth: vm.isAnalyzing ? 1.15 : 0.85
            )
        )
    }

    private var pillDotColor: Color {
        if vm.isP0Shield { return Color.gray }
        if vm.isMuted { return Color.gray.opacity(0.6) }
        if vm.isAnalyzing { return Color.cyan }
        return Color(red: 0.45, green: 0.68, blue: 1.0)
    }

    private func expandedCard(_ adv: HUDAdvice) -> some View {
        let items = adv.selectableItems
        let shape = RoundedRectangle(cornerRadius: 18, style: .continuous)
        let providerFooter: String = {
            if let lbl = adv.provider_label, !lbl.isEmpty { return lbl }
            if let m = adv.model, !m.isEmpty { return m }
            if let src = adv.source, !src.isEmpty { return src }
            return "Shadow Copilot"
        }()

        return VStack(alignment: .leading, spacing: 9) {
            // Header
            HStack(spacing: 6) {
                ClickRippleDot(color: accentColor, pulseID: vm.clickRippleCount)

                Text(adv.task_label ?? "Live Assistance")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundColor(.white.opacity(0.96))
                    .lineLimit(1)

                Spacer(minLength: 4)

                Text(badgeText)
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundColor(accentColor)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(accentColor.opacity(0.16))
                    .cornerRadius(6)

                Button(action: { vm.collapse(dismissCurrent: true) }) {
                    Image(systemName: "xmark")
                        .font(.system(size: 9.5, weight: .bold))
                        .foregroundColor(.white.opacity(0.6))
                        .frame(width: 18, height: 18)
                        .background(Color.white.opacity(0.08))
                        .clipShape(Circle())
                }
                .buttonStyle(.plain)
            }

            if let summary = adv.suggestion, !summary.isEmpty,
               items.count > 1 || (items.first?.copy_text != summary) {
                Text(summary)
                    .font(.system(size: 11.5, weight: .regular))
                    .foregroundColor(.white.opacity(0.80))
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
            }

            // Selectable Copyable Options (↑↓ / 1-3 / Click -> Enter copies & exits!)
            VStack(alignment: .leading, spacing: 5) {
                ForEach(Array(items.enumerated()), id: \.offset) { idx, item in
                    let isSelected = vm.isSelectMode && (idx == vm.selectedIndex)
                    Button(action: {
                        vm.selectItem(at: idx)
                        vm.copySelectedAndExit()
                    }) {
                        HStack(alignment: .top, spacing: 7) {
                            Text("\(idx + 1)")
                                .font(.system(size: 10, weight: .bold, design: .rounded))
                                .foregroundColor(isSelected ? .black : .white.opacity(0.75))
                                .frame(width: 17, height: 17)
                                .background(isSelected ? Color.cyan : Color.white.opacity(0.14))
                                .clipShape(Circle())
                                .padding(.top, 1)

                            VStack(alignment: .leading, spacing: 2) {
                                if !item.title.isEmpty && item.title != item.copy_text {
                                    Text(item.title)
                                        .font(.system(size: 10.5, weight: .semibold))
                                        .foregroundColor(isSelected ? Color.cyan : .white.opacity(0.72))
                                        .lineLimit(1)
                                }
                                Text(item.copy_text)
                                    .font(.system(size: 12, weight: isSelected ? .medium : .regular))
                                    .foregroundColor(.white.opacity(isSelected ? 1.0 : 0.90))
                                    .lineSpacing(2.5)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .multilineTextAlignment(.leading)
                            }
                            Spacer(minLength: 2)
                            if isSelected {
                                Text("↩ Copy")
                                    .font(.system(size: 9.5, weight: .semibold))
                                    .foregroundColor(.cyan)
                                    .padding(.horizontal, 5)
                                    .padding(.vertical, 2)
                                    .background(Color.cyan.opacity(0.16))
                                    .cornerRadius(5)
                            }
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 6)
                        .background(
                            RoundedRectangle(cornerRadius: 9)
                                .fill(isSelected ? Color.cyan.opacity(0.18) : Color.white.opacity(0.06))
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 9)
                                .strokeBorder(
                                    isSelected ? Color.cyan.opacity(0.90) : Color.white.opacity(0.10),
                                    lineWidth: isSelected ? 1.2 : 0.6
                                )
                        )
                    }
                    .buttonStyle(.plain)
                }
            }

            // Action Buttons (Let AI Do It / Todo / Calendar / Mute 30m)
            HStack(spacing: 6) {
                Button(action: { vm.delegateToAIAction() }) {
                    HStack(spacing: 4) {
                        Image(systemName: "bolt.fill")
                            .font(.system(size: 10, weight: .bold))
                        Text((adv.ai_action_label?.isEmpty == false ? adv.ai_action_label! : "Let AI Do It"))
                            .font(.system(size: 10.5, weight: .semibold))
                            .lineLimit(1)
                    }
                    .foregroundColor(.white)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(
                        LinearGradient(
                            colors: [Color(red: 0.44, green: 0.42, blue: 0.98), Color(red: 0.16, green: 0.68, blue: 0.96)],
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                    )
                    .cornerRadius(7)
                    .shadow(color: Color(red: 0.35, green: 0.50, blue: 1.0).opacity(0.45), radius: 5, x: 0, y: 2)
                }
                .buttonStyle(.plain)

                actionButton(icon: "checklist", label: "Todo", tint: .white) {
                    vm.addTodoAction()
                }
                actionButton(icon: "calendar.badge.plus", label: "Cal", tint: .white) {
                    vm.addCalendarAction()
                }
                Spacer(minLength: 2)
                actionButton(icon: "bell.slash", label: "Mute", tint: .white.opacity(0.75)) {
                    vm.muteFor30Minutes()
                }
            }

            // Keyboard Hint Bar
            HStack(spacing: 4) {
                if vm.isSelectMode {
                    Image(systemName: "keyboard")
                        .font(.system(size: 9.5))
                        .foregroundColor(.cyan)
                    Text("↑↓ Select · ↩ Copy · ⌘↩/A AI · Esc")
                        .font(.system(size: 9.8, weight: .medium))
                        .foregroundColor(.cyan)
                } else {
                    Text("⌥⌥ Select · ↩ Copy · ⌘↩ Let AI Do It")
                        .font(.system(size: 10))
                        .foregroundColor(.white.opacity(0.48))
                }
                Spacer()
                Text(providerFooter)
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundColor(.white.opacity(0.38))
                    .lineLimit(1)
            }
        }
        .padding(14)
        .frame(width: 348)
        .background(
            ZStack {
                LiquidGlassBackground(cornerRadius: 18)
                LinearGradient(
                    colors: [
                        Color(red: 0.08, green: 0.10, blue: 0.16).opacity(0.56),
                        Color(red: 0.05, green: 0.06, blue: 0.10).opacity(0.66)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            }
        )
        .clipShape(shape)
        .overlay(
            shape.strokeBorder(
                vm.isSelectMode
                    ? LinearGradient(colors: [Color.cyan.opacity(0.98), Color(red: 0.45, green: 0.65, blue: 1.0).opacity(0.85)], startPoint: .topLeading, endPoint: .bottomTrailing)
                    : LinearGradient(colors: [Color.white.opacity(0.38), Color.white.opacity(0.09)], startPoint: .topLeading, endPoint: .bottomTrailing),
                lineWidth: vm.isSelectMode ? 1.6 : 0.9
            )
        )
    }

    private func actionButton(icon: String, label: String, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: icon)
                    .font(.system(size: 10, weight: .medium))
                Text(label)
                    .font(.system(size: 10.5, weight: .medium))
            }
            .foregroundColor(tint)
            .padding(.horizontal, 8)
            .padding(.vertical, 4.5)
            .background(Color.white.opacity(0.11))
            .cornerRadius(7)
            .overlay(
                RoundedRectangle(cornerRadius: 7)
                    .strokeBorder(Color.white.opacity(0.14), lineWidth: 0.6)
            )
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Interactive Key-Capable Floating Panel

final class FloatingHUDPanel: NSPanel {
    var allowKeyFocus: Bool = false
    var onKeyEvent: ((NSEvent) -> Bool)?

    init(contentView: NSView) {
        super.init(
            contentRect: NSRect(x: 200, y: 200, width: 40, height: 32),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        self.level = .statusBar
        self.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        self.isOpaque = false
        self.backgroundColor = .clear
        self.hasShadow = true
        self.ignoresMouseEvents = true
        self.isMovableByWindowBackground = false
        self.hidesOnDeactivate = false
        contentView.wantsLayer = true
        contentView.layer?.backgroundColor = NSColor.clear.cgColor
        self.contentView = contentView
    }

    override var canBecomeKey: Bool { allowKeyFocus }
    override var canBecomeMain: Bool { false }

    override func keyDown(with event: NSEvent) {
        if let handler = onKeyEvent, handler(event) {
            return
        }
        super.keyDown(with: event)
    }
}

// MARK: - App Delegate & Double-Tap Option Controller

@MainActor
final class ShadowHUDAppDelegate: NSObject, NSApplicationDelegate {
    private let vm = HUDViewModel()
    private var panel: FloatingHUDPanel!
    private var hostingView: NSHostingView<HUDContentView>!
    private var statusItem: NSStatusItem!

    private var followTimer: Timer?
    private var senseTimer: Timer?
    private var localKeyMonitor: Any?
    private var globalFlagsMonitor: Any?
    private var localFlagsMonitor: Any?
    private var globalClickMonitor: Any?

    private var currentOrigin: NSPoint = .zero
    private var cachedPanelSize: NSSize = NSSize(width: 40, height: 32)
    private var lastAdviceMtime: Date = .distantPast
    private var lastContextMtime: Date = .distantPast
    private var myPID: Int32 = ProcessInfo.processInfo.processIdentifier

    // Hardware-accurate double-tap Option (⌥⌥) & left-click state
    private var prevOptionDown: Bool = false
    private var optionPressStart: Date = .distantPast
    private var lastOptionTapRelease: Date = .distantPast
    private var selectModeEnteredAt: Date = .distantPast
    private var prevLeftButtonDown: Bool = false
    private var lastClickTriggerAt: Date = .distantPast
    private var clickDownPoint: NSPoint = .zero
    private var previousFrontApp: NSRunningApplication? = nil

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)

        hostingView = NSHostingView(rootView: HUDContentView(vm: vm))
        panel = FloatingHUDPanel(contentView: hostingView)
        panel.onKeyEvent = { [weak self] event in
            return self?.handleSelectKey(event) ?? false
        }

        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self = self, self.vm.isSelectMode else { return event }
            return self.handleSelectKey(event) ? nil : event
        }

        globalFlagsMonitor = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] _ in
            Task { @MainActor in
                self?.checkDoubleTapOption()
            }
        }
        localFlagsMonitor = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            Task { @MainActor in
                self?.checkDoubleTapOption()
            }
            return event
        }

        globalClickMonitor = NSEvent.addGlobalMonitorForEvents(matching: .leftMouseUp) { [weak self] _ in
            Task { @MainActor in
                self?.handleGlobalLeftClick(at: NSEvent.mouseLocation)
            }
        }

        NotificationCenter.default.addObserver(
            forName: NSApplication.didResignActiveNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                guard let self = self, self.vm.isSelectMode else { return }
                if Date().timeIntervalSince(self.selectModeEnteredAt) > 0.35 {
                    self.vm.exitSelectMode(collapseCard: false)
                }
            }
        }

        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didActivateApplicationNotification,
            object: nil,
            queue: .main
        ) { [weak self] note in
            Task { @MainActor in
                guard let self = self else { return }
                guard let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication else { return }
                if app.processIdentifier == self.myPID { return }
                if self.vm.isExpanded && !self.vm.isSelectMode {
                    self.vm.collapse(dismissCurrent: false)
                }
            }
        }

        let mouse = NSEvent.mouseLocation
        currentOrigin = NSPoint(x: mouse.x + 22, y: mouse.y - 30)
        resizeAndPlace(immediate: true)
        panel.orderFrontRegardless()

        vm.onLayoutChange = { [weak self] in
            self?.scheduleResize(immediate: false)
            self?.refreshMenuState()
        }
        vm.onExitSelectMode = { [weak self] in
            self?.deactivateSelectModeAndRestoreFocus()
        }

        setupStatusBarMenu()
        startLoops()
    }

    // MARK: Keyboard Handling in Select Mode

    private func handleSelectKey(_ event: NSEvent) -> Bool {
        guard vm.isSelectMode else { return false }
        switch event.keyCode {
        case 125, 48: // Down arrow or Tab
            vm.moveSelection(delta: 1)
            return true
        case 126: // Up arrow
            vm.moveSelection(delta: -1)
            return true
        case 36, 76: // Cmd+Return -> Let AI Do It; plain Return -> Copy & immediately exit
            if event.modifierFlags.contains(.command) {
                vm.delegateToAIAction()
            } else {
                vm.copySelectedAndExit()
            }
            return true
        case 53: // Escape -> Exit without copying
            vm.exitSelectMode(collapseCard: true)
            return true
        case 18:
            vm.selectItem(at: 0)
            return true
        case 19:
            vm.selectItem(at: 1)
            return true
        case 20:
            vm.selectItem(at: 2)
            return true
        default:
            if let chars = event.charactersIgnoringModifiers?.lowercased() {
                if chars == "j" { vm.moveSelection(delta: 1); return true }
                if chars == "k" { vm.moveSelection(delta: -1); return true }
                if chars == "a" { vm.delegateToAIAction(); return true }
            }
            return false
        }
    }

    private func enterSelectMode() {
        if !vm.isExpanded {
            guard vm.advice != nil else {
                vm.isAnalyzing = true
                emitCursorContext(force: true, trigger: "manual")
                return
            }
            vm.isExpanded = true
            vm.expandedAt = Date()
        }
        if vm.isHidden {
            vm.isHidden = false
            panel.orderFrontRegardless()
        }

        let front = NSWorkspace.shared.frontmostApplication
        if front?.processIdentifier != myPID {
            previousFrontApp = front
        }

        vm.isSelectMode = true
        vm.selectedIndex = 0
        selectModeEnteredAt = Date()
        resizeAndPlace(immediate: false)

        panel.allowKeyFocus = true
        panel.ignoresMouseEvents = false
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
            guard let self = self, self.vm.isSelectMode else { return }
            NSApp.activate(ignoringOtherApps: true)
            self.panel.makeKeyAndOrderFront(nil)
        }
    }

    private func deactivateSelectModeAndRestoreFocus() {
        panel.allowKeyFocus = false
        panel.ignoresMouseEvents = true
        panel.orderFrontRegardless()
        if let prev = previousFrontApp, !prev.isTerminated {
            prev.activate(options: [])
        }
        previousFrontApp = nil
    }

    private func checkDoubleTapOption() {
        let cgFlags = CGEventSource.flagsState(.combinedSessionState)
        let optionOnly = cgFlags.contains(.maskAlternate)
            && !cgFlags.contains(.maskCommand)
            && !cgFlags.contains(.maskControl)
            && !cgFlags.contains(.maskShift)
        let now = Date()

        if optionOnly && !prevOptionDown {
            optionPressStart = now
            if now.timeIntervalSince(lastOptionTapRelease) <= 0.50 {
                lastOptionTapRelease = .distantPast
                if vm.isSelectMode {
                    vm.exitSelectMode(collapseCard: true)
                } else {
                    enterSelectMode()
                }
            }
        } else if !optionOnly && prevOptionDown {
            if now.timeIntervalSince(optionPressStart) <= 0.45 {
                lastOptionTapRelease = now
            } else {
                lastOptionTapRelease = .distantPast
            }
        }
        prevOptionDown = optionOnly
    }

    // MARK: Status Bar Menu

    private func setupStatusBarMenu() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let btn = statusItem.button {
            btn.title = "✦"
            btn.toolTip = "Shadow Copilot HUD (Double-tap ⌥ to select · ↩ to copy)"
        }
        refreshMenuState()
    }

    private func readAIHeartbeat() -> AIHeartbeat? {
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: ShadowPaths.aiAliveFile.path),
              let mtime = attrs[.modificationDate] as? Date,
              Date().timeIntervalSince(mtime) < 25.0,
              let data = try? Data(contentsOf: ShadowPaths.aiAliveFile),
              let hb = try? JSONDecoder().decode(AIHeartbeat.self, from: data) else {
            return nil
        }
        return hb
    }

    private func refreshMenuState() {
        let menu = NSMenu()
        let statusLine: String
        if vm.isHidden {
            statusLine = "Shadow Copilot · Hidden"
        } else if vm.isMuted {
            statusLine = "Shadow Copilot · Muted"
        } else if vm.isP0Shield {
            statusLine = "Shadow Copilot · P0 Privacy Shield"
        } else {
            statusLine = "Shadow Copilot · Click-Triggered"
        }
        let header = NSMenuItem(title: statusLine, action: nil, keyEquivalent: "")
        header.isEnabled = false
        menu.addItem(header)

        let hb = readAIHeartbeat()
        let engineLabel: String
        if let hb = hb {
            let pName = hb.provider_label ?? hb.provider ?? "AI"
            let mName = hb.model ?? ""
            engineLabel = mName.isEmpty ? "🟢 AI Online (\(pName))" : "🟢 AI Online (\(pName) · \(mName))"
        } else {
            engineLabel = "🟡 Local Mode (AI worker offline)"
        }
        let engineItem = NSMenuItem(title: engineLabel, action: nil, keyEquivalent: "")
        engineItem.isEnabled = false
        menu.addItem(engineItem)

        let tipItem = NSMenuItem(title: "Shortcut: ⌥⌥ Select · ↩ Copy · ⌘↩ Let AI Do It", action: nil, keyEquivalent: "")
        tipItem.isEnabled = false
        menu.addItem(tipItem)
        menu.addItem(.separator())

        let analyzeItem = NSMenuItem(title: "✨ Analyze Screen Now", action: #selector(menuAnalyzeNow), keyEquivalent: "")
        analyzeItem.target = self
        menu.addItem(analyzeItem)

        let toggleVisTitle = vm.isHidden ? "👁 Show Floating HUD" : "🙈 Hide Floating HUD"
        let visItem = NSMenuItem(title: toggleVisTitle, action: #selector(menuToggleHidden), keyEquivalent: "")
        visItem.target = self
        menu.addItem(visItem)

        let muteTitle = vm.isMuted ? "🔔 Unmute" : "🔇 Mute for 30 min"
        let muteItem = NSMenuItem(title: muteTitle, action: #selector(menuToggleMute), keyEquivalent: "")
        muteItem.target = self
        menu.addItem(muteItem)

        let openTitle = (ShadowPaths.loadRuntime().obsidian_vault?.isEmpty == false)
            ? "📓 Open Today's Obsidian Note"
            : "📂 Open AI Outputs Folder"
        let openItem = NSMenuItem(title: openTitle, action: #selector(menuOpenOutputs), keyEquivalent: "")
        openItem.target = self
        menu.addItem(openItem)

        menu.addItem(.separator())
        let quitItem = NSMenuItem(title: "Quit ShadowHUD", action: #selector(menuQuit), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
        statusItem.button?.title = vm.isHidden ? "✧" : (vm.isMuted ? "☾" : "✦")
    }

    @objc private func menuAnalyzeNow() {
        if vm.isHidden { vm.isHidden = false; panel.orderFrontRegardless() }
        if vm.isMuted { vm.unmute() }
        vm.isAnalyzing = true
        emitCursorContext(force: true, trigger: "manual")
        refreshMenuState()
    }

    @objc private func menuToggleHidden() {
        vm.isHidden.toggle()
        if vm.isHidden {
            if vm.isSelectMode { vm.exitSelectMode(collapseCard: true) }
            panel.orderOut(nil)
        } else {
            panel.orderFrontRegardless()
            resizeAndPlace(immediate: true)
        }
        refreshMenuState()
    }

    @objc private func menuToggleMute() {
        if vm.isMuted {
            vm.unmute()
        } else {
            vm.muteFor30Minutes()
        }
        refreshMenuState()
    }

    @objc private func menuOpenOutputs() {
        let rt = ShadowPaths.loadRuntime()
        if let vault = rt.obsidian_vault, !vault.isEmpty {
            let subdir = (rt.shadow_subdir?.isEmpty == false) ? rt.shadow_subdir! : "Shadow"
            let dfMonth = DateFormatter()
            dfMonth.dateFormat = "yyyy-MM"
            let dfDay = DateFormatter()
            dfDay.dateFormat = "yyyy-MM-dd"
            let now = Date()
            let path = "\(vault)/\(subdir)/Daily/\(dfMonth.string(from: now))/\(dfDay.string(from: now)).md"
            let enc = path.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? path
            if let url = URL(string: "obsidian://open?path=\(enc)") {
                NSWorkspace.shared.open(url)
                return
            }
        }
        try? FileManager.default.createDirectory(at: ShadowPaths.outputsDir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(ShadowPaths.outputsDir)
    }

    @objc private func menuQuit() {
        NSApp.terminate(nil)
    }

    // MARK: Timers & Positioning

    private func startLoops() {
        followTimer = Timer.scheduledTimer(withTimeInterval: 0.025, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.onFollowTick()
            }
        }
        RunLoop.main.add(followTimer!, forMode: .common)

        senseTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.onSenseTick()
            }
        }
        RunLoop.main.add(senseTimer!, forMode: .common)
    }

    private func computeTargetOrigin(mouse: NSPoint, size: NSSize) -> NSPoint {
        let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main
        let vf = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)

        var tx = mouse.x + (vm.isExpanded ? 24 : 20)
        var ty = mouse.y - size.height - (vm.isExpanded ? 16 : 12)

        if tx + size.width > vf.maxX - 8 {
            tx = mouse.x - size.width - 20
        }
        if ty < vf.minY + 8 {
            ty = mouse.y + 22
        }
        tx = max(vf.minX + 8, min(tx, vf.maxX - size.width - 8))
        ty = max(vf.minY + 8, min(ty, vf.maxY - size.height - 8))
        return NSPoint(x: tx, y: ty)
    }

    private func scheduleResize(immediate: Bool) {
        DispatchQueue.main.async { [weak self] in
            self?.resizeAndPlace(immediate: immediate)
        }
    }

    private func resizeAndPlace(immediate: Bool) {
        hostingView.layoutSubtreeIfNeeded()
        let fit = hostingView.fittingSize
        let targetSize = NSSize(width: max(40, ceil(fit.width)), height: max(28, ceil(fit.height)))
        cachedPanelSize = targetSize
        if abs(panel.frame.width - targetSize.width) > 0.5 || abs(panel.frame.height - targetSize.height) > 0.5 {
            panel.setContentSize(targetSize)
            panel.invalidateShadow()
        }
        if immediate {
            let target = computeTargetOrigin(mouse: NSEvent.mouseLocation, size: targetSize)
            currentOrigin = target
            panel.setFrameOrigin(target)
        }
    }

    private func handleGlobalLeftClick(at point: NSPoint) {
        guard !vm.isHidden, !vm.isMuted, !vm.isSelectMode else { return }
        if panel.frame.contains(point) { return }
        if let scr = NSScreen.screens.first(where: { NSMouseInRect(point, $0.frame, false) }) ?? NSScreen.main {
            if point.y >= scr.frame.maxY - 26 { return }
        }
        let now = Date()
        guard now.timeIntervalSince(lastClickTriggerAt) >= 1.6 else { return }
        lastClickTriggerAt = now

        if vm.isExpanded && !vm.isSelectMode {
            vm.collapse(dismissCurrent: false)
        }
        ClickRippleEffect.show(at: point)
        vm.clickRippleCount += 1
        vm.isAnalyzing = true
        scheduleResize(immediate: false)

        // Wait 180ms for clicked UI to settle before capturing pinpoint spotlight + full screen
        let clickPoint = point
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) { [weak self] in
            self?.emitCursorContext(force: true, trigger: "click", overridePoint: clickPoint)
        }
    }

    private func checkLeftClickEdge() {
        let leftDown = (NSEvent.pressedMouseButtons & 1) != 0
        let pos = NSEvent.mouseLocation
        if leftDown && !prevLeftButtonDown {
            clickDownPoint = pos
        } else if !leftDown && prevLeftButtonDown {
            if hypot(pos.x - clickDownPoint.x, pos.y - clickDownPoint.y) <= 45 {
                handleGlobalLeftClick(at: pos)
            }
        }
        prevLeftButtonDown = leftDown
    }

    private func onFollowTick() {
        checkDoubleTapOption()
        checkLeftClickEdge()

        guard !vm.isHidden else { return }
        if vm.isSelectMode { return }

        let target = computeTargetOrigin(mouse: NSEvent.mouseLocation, size: cachedPanelSize)
        let dx = target.x - currentOrigin.x
        let dy = target.y - currentOrigin.y
        if hypot(dx, dy) < 0.8 { return }
        let alpha: CGFloat = 0.24
        currentOrigin = NSPoint(x: currentOrigin.x + dx * alpha, y: currentOrigin.y + dy * alpha)
        panel.setFrameOrigin(currentOrigin)
    }

    private func onSenseTick() {
        if let until = vm.muteUntil, until <= Date() {
            vm.unmute()
        }

        if vm.isExpanded, !vm.isSelectMode, let exp = vm.expandedAt {
            let ttl = vm.advice?.ttl_seconds ?? 35.0
            if Date().timeIntervalSince(exp) >= ttl {
                vm.collapse(dismissCurrent: false)
            }
        }

        if let attrs = try? FileManager.default.attributesOfItem(atPath: ShadowPaths.adviceFile.path),
           let mtime = attrs[.modificationDate] as? Date,
           mtime > lastAdviceMtime {
            lastAdviceMtime = mtime
            if let data = try? Data(contentsOf: ShadowPaths.adviceFile),
               let adv = try? JSONDecoder().decode(HUDAdvice.self, from: data) {
                vm.applyAdvice(adv)
            }
        }

        if let ctxAttrs = try? FileManager.default.attributesOfItem(atPath: ShadowPaths.contextFile.path),
           let ctxMtime = ctxAttrs[.modificationDate] as? Date {
            let waiting = (readAIHeartbeat() != nil) && ctxMtime > lastAdviceMtime && Date().timeIntervalSince(ctxMtime) < 12.0
            if vm.isAnalyzing != waiting {
                vm.isAnalyzing = waiting
                scheduleResize(immediate: false)
            }
            if ctxMtime > lastContextMtime {
                lastContextMtime = ctxMtime
                refreshMenuState()
            }
        }
    }

    private func windowUnderCursor(_ cocoaPoint: NSPoint) -> (appName: String, title: String) {
        let primaryHeight = NSScreen.screens.first?.frame.height ?? 900
        let cgPoint = CGPoint(x: cocoaPoint.x, y: primaryHeight - cocoaPoint.y)

        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            let front = NSWorkspace.shared.frontmostApplication?.localizedName ?? "Desktop"
            return (front, "")
        }
        for info in list {
            let pid = (info[kCGWindowOwnerPID as String] as? Int32) ?? 0
            if pid == myPID { continue }
            let layer = (info[kCGWindowLayer as String] as? Int) ?? 0
            if layer != 0 { continue }
            guard let boundsDict = info[kCGWindowBounds as String] as? [String: Any],
                  let rect = CGRect(dictionaryRepresentation: boundsDict as CFDictionary) else { continue }
            if rect.contains(cgPoint) {
                let owner = (info[kCGWindowOwnerName as String] as? String) ?? ""
                let title = (info[kCGWindowName as String] as? String) ?? ""
                if !owner.isEmpty && owner != "Window Server" && owner != "Dock" {
                    return (owner, title)
                }
            }
        }
        let front = NSWorkspace.shared.frontmostApplication?.localizedName ?? "Desktop"
        return (front, "")
    }

    private func emitCursorContext(
        force: Bool,
        trigger: String = "click",
        overridePoint: NSPoint? = nil
    ) {
        let mouse = overridePoint ?? NSEvent.mouseLocation
        let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) }) ?? NSScreen.main
        let sf = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let normX = max(0.0, min(1.0, (mouse.x - sf.minX) / max(sf.width, 1)))
        let normY = max(0.0, min(1.0, 1.0 - (mouse.y - sf.minY) / max(sf.height, 1)))

        // Tight 28% x 16% pinpoint spotlight centered on the exact clicked item
        let focusCropStr: String
        if trigger == "click" {
            let fw = 0.28
            let fh = 0.16
            let fx = max(0.0, min(1.0 - fw, normX - fw / 2.0))
            let fy = max(0.0, min(1.0 - fh, normY - fh / 2.0))
            focusCropStr = String(format: "%.3f,%.3f,%.3f,%.3f", fx, fy, fw, fh)
        } else {
            focusCropStr = ""
        }

        let (appName, title) = windowUnderCursor(mouse)
        let bundleId = NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? ""
        vm.currentAppLabel = appName

        let mouseDisplayID = (screen?.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
        let payload = HUDCursorPayload(
            ts: Date().timeIntervalSince1970,
            trigger: trigger,
            force: force,
            mx: Double(mouse.x),
            my: Double(mouse.y),
            norm_x: Double(normX),
            norm_y: Double(normY),
            crop: "0.000,0.000,1.000,1.000",
            focus_crop: focusCropStr,
            mouse_display_id: mouseDisplayID,
            app_name: appName,
            window_title: title,
            bundle_id: bundleId
        )
        ShadowPaths.atomicWrite(payload, to: ShadowPaths.cursorFile)
    }
}

// MARK: - Entry Point

@main
struct ShadowHUDMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = ShadowHUDAppDelegate()
        app.delegate = delegate
        app.run()
    }
}
