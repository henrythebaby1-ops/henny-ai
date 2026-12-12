// Henny AI menu-bar app: runs start.sh as a child so the bot inherits this app's Full Disk Access.
import AppKit

final class Henny: NSObject, NSApplicationDelegate {
    let dir = Bundle.main.bundleURL.deletingLastPathComponent()
    var flag: URL { dir.appendingPathComponent(".needs-full-disk-access") }
    var log: URL { dir.appendingPathComponent("henny.log") }
    var item: NSStatusItem!
    var statusLine = NSMenuItem(title: "Starting…", action: nil, keyEquivalent: "")
    var bot: Process?
    var quitting = false
    var warned = false

    func applicationDidFinishLaunching(_ n: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "🐔"
        let m = NSMenu()
        m.addItem(withTitle: "Henny AI", action: nil, keyEquivalent: "")
        m.addItem(statusLine)
        m.addItem(.separator())
        m.addItem(withTitle: "Open Log", action: #selector(openLog), keyEquivalent: "l")
        m.addItem(withTitle: "Restart", action: #selector(restart), keyEquivalent: "r")
        m.addItem(withTitle: "Quit Henny AI", action: #selector(quit), keyEquivalent: "q")
        for i in m.items { i.target = self }
        item.menu = m
        try? FileManager.default.removeItem(at: flag)
        start()
    }

    func set(_ s: String) { DispatchQueue.main.async { self.statusLine.title = s } }

    func start() {
        guard !quitting else { return }
        if !FileManager.default.fileExists(atPath: log.path) { FileManager.default.createFile(atPath: log.path, contents: nil) }
        let h = try! FileHandle(forWritingTo: log); h.seekToEndOfFile()
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [dir.appendingPathComponent("start.sh").path, "--service"]
        p.currentDirectoryURL = dir
        p.standardOutput = h; p.standardError = h
        p.terminationHandler = { [weak self] _ in DispatchQueue.main.async { self?.stopped() } }
        do { try p.run(); bot = p; set("● Listening for /hai") }
        catch { set("✕ Couldn't start: \(error.localizedDescription)") }
    }

    func stopped() {
        bot = nil
        if quitting { return }
        if FileManager.default.fileExists(atPath: flag.path) {
            set("✕ Needs Full Disk Access")
            if !warned { warned = true; askForAccess() }
            return
        }
        set("↻ Restarting…")
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { self.start() }
    }

    func askForAccess() {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "Henny AI needs Full Disk Access"
        a.informativeText = "That's how it sees new messages.\n\nIn Settings, turn on “Henny AI” (or click + and add it from \(dir.path)). Then choose Restart from the 🐔 menu."
        a.addButton(withTitle: "Open Settings"); a.addButton(withTitle: "Later")
        if a.runModal() == .alertFirstButtonReturn {
            NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!)
        }
    }

    @objc func openLog() { NSWorkspace.shared.open(log) }
    @objc func restart() {
        warned = false
        try? FileManager.default.removeItem(at: flag)
        if let b = bot { b.terminate() } else { start() }
    }
    @objc func quit() {
        quitting = true
        bot?.terminate()
        NSApp.terminate(nil)
    }
    func applicationWillTerminate(_ n: Notification) { quitting = true; bot?.terminate() }
}

let app = NSApplication.shared
let d = Henny()
app.delegate = d
app.setActivationPolicy(.accessory)
app.run()
