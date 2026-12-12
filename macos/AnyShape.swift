// Any Shape for macOS: a native window around a project's daemon.
//
// Opens a project folder (argument, open panel, a folder dropped on the icon, recent projects),
// attaches to the daemon named in `.anyshape/daemon.json` or starts one, with the interpreter inside the
// app (a build by `tools/bundle`) or this repository's Python (`macos/build.sh`), and shows the daemon's page. A daemon this app started stops when its window closes or
// the app quits, unless it is busy with a command. `--url URL` (what `anyshape open` passes) attaches
// to a daemon started elsewhere without reading the folder. Menu items send the verbs an agent types.
//
// stdout carries one record per line for agents and tests:
//   window id=N project=DIR | daemon started=PID | page port=P | cmd argv=... code=N | daemon stopped=PID
// Flags: --menu prints the menu and exits; --iconset DIR writes the icon; --install-cli DIR writes
// the `anyshape` launcher; --new DIR creates a project as File > New Project does.
// `-AnyShapeNoRecent YES` keeps a run out of recents and saved window frames.
// Test hooks: ANYSHAPE_MACOS_SHOT=FILE snapshots the window once the page loads and again at each
// SIGUSR1; ANYSHAPE_MACOS_POINTERS=mouse stands in for the attached pointing devices; ANYSHAPE_MACOS_PRESS="cmd+b ..." presses shortcuts then (after ANYSHAPE_MACOS_PRESS_DELAY s).
import AppKit
import IOKit.hid
import PDFKit
import UniformTypeIdentifiers
import WebKit

// MARK: - settings

let env = ProcessInfo.processInfo.environment
let info = Bundle.main.infoDictionary ?? [:]

func setting(_ envKey: String, _ plistKey: String, _ fallback: String) -> String {
    if let v = env[envKey], !v.isEmpty { return v }
    if let v = info[plistKey] as? String, !v.isEmpty { return v }
    return fallback
}

/// The command line inside an app built by `tools/bundle`: it also runs `-m MODULE`, as an interpreter
/// does. Such an app runs nothing else, whatever the environment names; nil in a checkout's build.
let carried: String? = info["AnyShapeCommit"] == nil ? nil
    : Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/anyshape").path
let repoRoot = carried == nil ? setting("ANYSHAPE_ROOT", "AnyShapeRoot", "") : ""
let python = carried ?? setting("ANYSHAPE_PYTHON", "AnyShapePython", "/usr/bin/python3")
let daemonModule = setting("ANYSHAPE_DAEMON", "AnyShapeDaemon", "anyshape.app.daemon")
let remember = !UserDefaults.standard.bool(forKey: "AnyShapeNoRecent")
/// Recent projects and the projects open at quit: the app's defaults, or the plist at ANYSHAPE_DEFAULTS
/// (a test's), which also leaves window frames and the system's recent documents alone.
let isolated = env["ANYSHAPE_DEFAULTS"].flatMap { $0.isEmpty ? nil : UserDefaults(suiteName: $0) }
let defaults = isolated ?? .standard
let dimmed = NSColor(srgbRed: 0x22 / 255.0, green: 0x27 / 255.0, blue: 0x2E / 255.0, alpha: 1)  // Dark Dimmed canvas
var canvas: NSColor { Settings.light ? .white : dimmed }
let startTimeout: TimeInterval = 60
let startNotice: TimeInterval = 3  // a start this slow says so in the window
// `anyshape open --sheet`: the model beside its materials sheet. `--sheet` reaches only a fresh launch
// (`open -a` hands a running app the files, not the arguments), so opening a project's `out/report.html`
// asks for the sheet too, whether the app is running or not.
let launchSheet = CommandLine.arguments.contains("--sheet")
/// `--url http://127.0.0.1:PORT/?token=T`: `anyshape open` hands over a daemon it started. The window loads
/// that address and reads nothing from disk, so a launch by the system waits on no folder permission.
let launchURL: URL? = CommandLine.arguments.firstIndex(of: "--url").flatMap { i in
    i + 1 < CommandLine.arguments.count ? URL(string: CommandLine.arguments[i + 1]) : nil
}

/// What the Settings window holds: data the page reads (units, snap, input, appearance: shell/native.js),
/// and the folder new projects go in, which stays here.
enum Settings {
    static let key = "AnyShapeSettings"
    static let first: [String: Any] = ["units": "mm", "snap": 1.0, "input": "automatic", "appearance": "dark"]
    static var page: [String: Any] { first.merging(defaults.dictionary(forKey: key) ?? [:]) { _, set in set } }
    static var onChange: () -> Void = {}

    static func set(_ k: String, _ v: Any) {
        var now = page
        now[k] = v
        defaults.set(now, forKey: key)
        record("setting", ["key": k, "value": v])
        onChange()
    }

    static var light: Bool {
        let a = page["appearance"] as? String
        return a == "light" || a == "system" && NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .aqua
    }
    /// nil follows the system.
    static var appearance: NSAppearance? {
        switch page["appearance"] as? String {
        case "light": return NSAppearance(named: .aqua)
        case "system": return nil
        default: return NSAppearance(named: .darkAqua)
        }
    }
    static var folder: URL {
        get {
            defaults.string(forKey: "AnyShapeFolder").map { URL(fileURLWithPath: $0) }
                ?? FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        }
        set { defaults.set(newValue.path, forKey: "AnyShapeFolder") }
    }
}

/// One project, one window, however its folder was named: the daemon reports `/private/var/...` where
/// the Finder says `/var/...`. By text alone, so an attached window reads nothing.
func windowKey(_ dir: URL) -> String {
    let p = dir.standardizedFileURL.path
    for r in ["/private/var/", "/private/tmp/", "/private/etc/"] where p.hasPrefix(r) { return String(p.dropFirst(8)) }
    return p
}

/// Is `url` the project's materials sheet, `out/report.*`?
func isSheet(_ url: URL, of dir: URL) -> Bool {
    let f = url.standardizedFileURL.resolvingSymlinksInPath()
    return f.deletingLastPathComponent().path == dir.appendingPathComponent("out").path
        && f.deletingPathExtension().lastPathComponent == "report"
}

func record(_ head: String, _ kv: KeyValuePairs<String, Any>) {
    var s = head
    for (k, v) in kv {
        let t = "\(v)"
        s += " \(k)=" + (t.isEmpty || t.contains(" ") ? "\"\(t)\"" : t)
    }
    print(s)
    fflush(stdout)
}

struct Failure: LocalizedError {
    let msg: String
    var errorDescription: String? { msg }
}

/// The project folder for a dropped or chosen URL: the folder holding `anyshape.json`, found at
/// the URL or above it, the way `Project.find` does.
func projectDir(_ url: URL) -> URL? {
    var d = url.standardizedFileURL.resolvingSymlinksInPath()
    if d.lastPathComponent == "anyshape.json" { d.deleteLastPathComponent() }
    while true {
        if FileManager.default.fileExists(atPath: d.appendingPathComponent("anyshape.json").path) { return d }
        let up = d.deletingLastPathComponent()
        if up.path == d.path { return nil }
        d = up
    }
}

// MARK: - the daemon of one project

final class Daemon {
    struct Endpoint { let port: Int; let token: String; let pid: Int32 }

    let dir: URL
    private var child: Process?  // only a daemon this app started
    /// Called on the main thread when a daemon this app started exits without this app asking: with what
    /// went wrong, or nil when it was told to stop.
    var onExit: (String?) -> Void = { _ in }
    private var cancelled = false
    private let lock = NSLock()
    private let queue = DispatchQueue(label: "anyshape.daemon")

    init(dir: URL) {
        self.dir = dir
        Daemon.lock.lock(); Daemon.all.add(self); Daemon.lock.unlock()
    }

    /// Every project's daemon handle, for a signal that must stop them off the main thread.
    private static let all = NSHashTable<Daemon>.weakObjects()
    private static let lock = NSLock()
    /// Started daemons left running to finish a command, held (under `lock`) until they exit.
    private static var left = Set<Process>()

    /// Stop every daemon this app started, in parallel, from any thread.
    static func stopAll() {
        lock.lock(); let list = all.allObjects; lock.unlock()
        DispatchQueue.concurrentPerform(iterations: list.count) { list[$0].stop() }
    }

    var stateDir: URL { dir.appendingPathComponent(".anyshape", isDirectory: true) }
    var log: URL { stateDir.appendingPathComponent("daemon.log") }

    func readState() -> Endpoint? {
        guard let data = try? Data(contentsOf: stateDir.appendingPathComponent("daemon.json")),
              let j = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let port = (j["port"] as? NSNumber)?.intValue, let token = j["token"] as? String
        else { return nil }
        return Endpoint(port: port, token: token, pid: (j["pid"] as? NSNumber)?.int32Value ?? 0)
    }

    /// No cache, no cookies: every answer comes from the daemon as it is now.
    static let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.urlCache = nil
        return URLSession(configuration: c)
    }()

    /// One HTTP exchange with the daemon. Blocking: never call it on the main thread.
    static func request(_ e: Endpoint, _ path: String, body: Any? = nil,
                        timeout: TimeInterval = 1) -> (status: Int, data: Data)? {
        var r = URLRequest(url: URL(string: "http://127.0.0.1:\(e.port)\(path)")!, timeoutInterval: timeout)
        r.setValue(e.token, forHTTPHeaderField: "X-Anyshape-Token")
        if let body {
            r.httpMethod = "POST"
            r.httpBody = try? JSONSerialization.data(withJSONObject: body)
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let done = DispatchSemaphore(value: 0)
        var result: (Int, Data)?
        session.dataTask(with: r) { data, resp, _ in
            if let h = resp as? HTTPURLResponse { result = (h.statusCode, data ?? Data()) }
            done.signal()
        }.resume()
        done.wait()
        return result
    }

    /// Is the daemon still running a command after `seconds`? The window's own commands take
    /// milliseconds; one that lasts is an agent's. False when the daemon does not say.
    static func busy(_ e: Endpoint, for seconds: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(seconds)
        while true {
            guard let r = request(e, "/api/ping"), r.status == 200,
                  let j = try? JSONSerialization.jsonObject(with: r.data) as? [String: Any],
                  j["busy"] as? Bool == true else { return false }
            if Date() >= deadline { return true }
            usleep(100_000)
        }
    }

    /// The daemon in `daemon.json` lives in this project's own folder, so a ping that the token
    /// opens is proof enough that it is this project's.
    func alive(_ e: Endpoint) -> Bool { Daemon.request(e, "/api/ping")?.status == 200 }

    /// Attach to the running daemon or start one, off the main thread; `done` runs on the main thread.
    func connect(_ done: @escaping (Result<Endpoint, Error>) -> Void) {
        queue.async {
            let r = Result { try self.attachOrStart() }
            DispatchQueue.main.async { done(r) }
        }
    }

    private var isCancelled: Bool { lock.lock(); defer { lock.unlock() }; return cancelled }

    /// An app that carries its own code replaces a daemon running any other, as `anyshape` does, unless
    /// a window or a command uses it. True once that daemon is gone.
    private func retire(_ e: Endpoint) -> Bool {
        guard carried != nil, e.pid > 0 else { return false }
        var buf = [CChar](repeating: 0, count: 4096)
        let inside = Bundle.main.bundleURL.resolvingSymlinksInPath().path + "/"
        guard proc_pidpath(e.pid, &buf, 4096) > 0,
              !URL(fileURLWithPath: String(cString: buf)).resolvingSymlinksInPath().path.hasPrefix(inside),
              let r = Daemon.request(e, "/api/ping"),
              let j = try? JSONSerialization.jsonObject(with: r.data) as? [String: Any],
              j["busy"] as? Bool != true, (j["windows"] as? Int ?? 0) == 0 else { return false }
        kill(e.pid, SIGTERM)
        for _ in 0..<500 where kill(e.pid, 0) == 0 { usleep(20_000) }
        return kill(e.pid, 0) != 0
    }

    private func attachOrStart() throws -> Endpoint {
        if let e = readState(), alive(e), !retire(e) { return e }
        if child == nil || child?.isRunning == false { try start() }
        let deadline = Date().addingTimeInterval(startTimeout)
        while Date() < deadline && !isCancelled {
            if let p = child, !p.isRunning {
                // Exit 0 at once: another daemon holds this project's lock and is starting. Attach to
                // it when it answers; it is not this app's to stop.
                if p.terminationReason == .exit && p.terminationStatus == 0 { child = nil; continue }
                throw Failure(msg: "The daemon exited with code \(p.terminationStatus).")
            }
            if let e = readState(), alive(e) { return e }
            Thread.sleep(forTimeInterval: 0.1)
        }
        if isCancelled { throw Failure(msg: "Cancelled.") }
        let quiet = ((try? FileManager.default.attributesOfItem(atPath: log.path))?[.size] as? Int ?? 0) == 0
        throw Failure(msg: "The daemon did not answer within \(Int(startTimeout)) s." + (quiet
            ? " It wrote nothing: macOS may be waiting for permission to read this folder or the"
              + " repository (Privacy & Security, Files and Folders)." : ""))
    }

    private func start() throws {
        let fm = FileManager.default
        try fm.createDirectory(at: stateDir, withIntermediateDirectories: true)
        if !fm.fileExists(atPath: log.path) { fm.createFile(atPath: log.path, contents: nil) }
        let out = try FileHandle(forWritingTo: log)
        out.seekToEndOfFile()
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-m", daemonModule, "--project", dir.path]
        var e = env
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        e.removeValue(forKey: "ANYSHAPE_NO_DAEMON")
        if !repoRoot.isEmpty { e["PYTHONPATH"] = repoRoot + (e["PYTHONPATH"].map { ":" + $0 } ?? "") }
        p.environment = e
        p.currentDirectoryURL = dir
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = out
        p.standardError = out
        do { try p.run() } catch {
            throw Failure(msg: "Could not start \(python): \(error.localizedDescription)")
        }
        try? out.close()
        child = p
        p.terminationHandler = { [weak self] p in
            guard let self, !self.isCancelled else { return }
            let how = p.terminationReason == .uncaughtSignal ? "was killed by signal \(p.terminationStatus)"
                : "exited with code \(p.terminationStatus)"
            let told = p.terminationReason == .exit ? p.terminationStatus == 0 : p.terminationStatus == SIGTERM
            DispatchQueue.main.async { self.onExit(told ? nil : "The daemon \(how).") }
        }
        record("daemon", ["started": p.processIdentifier, "project": dir.path])
    }

    /// Did this app start the daemon with this process id?
    func started(_ pid: Int32) -> Bool { queue.sync { child?.processIdentifier == pid } }

    /// Stop the daemon if this app started it: SIGTERM, then SIGKILL after `grace` seconds, and reap.
    func stop(grace: TimeInterval = 5) {
        lock.lock(); cancelled = true; lock.unlock()
        queue.sync {
            guard let p = child else { return }
            child = nil
            let pid = p.processIdentifier
            if p.isRunning, let e = readState(), Daemon.busy(e, for: 2) {
                // A long command is running, an agent's: a signal would cut it off. The daemon finishes it
                // and exits on its own once idle; this app still reaps it if it outlives the window.
                p.terminationHandler = { p in Daemon.lock.lock(); Daemon.left.remove(p); Daemon.lock.unlock() }
                Daemon.lock.lock(); if p.isRunning { Daemon.left.insert(p) }; Daemon.lock.unlock()
                record("daemon", ["left": pid, "why": "busy"])
                return
            }
            var killed = 0
            if p.isRunning {
                p.terminate()
                let deadline = Date().addingTimeInterval(grace)  // a kernel import can hold off SIGTERM
                while p.isRunning && Date() < deadline { usleep(20_000) }
                if p.isRunning { kill(pid, SIGKILL); killed = 1 }
            }
            p.waitUntilExit()
            record("daemon", ["stopped": pid, "killed": killed])
        }
    }
}

// MARK: - what the page is told

/// Which pointing devices are attached: "trackpad", "mouse", both or neither. The system's device list
/// names them without being opened, so this reads no input and asks for no permission.
final class Pointers {
    static let shared = Pointers()
    private let manager = IOHIDManagerCreate(kCFAllocatorDefault, IOOptionBits(kIOHIDOptionsTypeNone))
    private(set) var kinds: [String] = []
    var onChange: () -> Void = {}

    func start() {
        let page = kIOHIDDeviceUsagePageKey, usage = kIOHIDDeviceUsageKey
        IOHIDManagerSetDeviceMatchingMultiple(manager, [
            [page: kHIDPage_GenericDesktop, usage: kHIDUsage_GD_Mouse],
            [page: kHIDPage_Digitizer, usage: kHIDUsage_Dig_TouchPad],
        ] as CFArray)
        let changed: IOHIDDeviceCallback = { _, _, _, _ in DispatchQueue.main.async { Pointers.shared.read() } }
        IOHIDManagerRegisterDeviceMatchingCallback(manager, changed, nil)
        IOHIDManagerRegisterDeviceRemovalCallback(manager, changed, nil)
        IOHIDManagerScheduleWithRunLoop(manager, CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue)
        read()
    }

    private func read() {
        let devices = IOHIDManagerCopyDevices(manager) as? Set<IOHIDDevice> ?? []
        let now = env["ANYSHAPE_MACOS_POINTERS"].map { $0.split(separator: ",").map(String.init) }
            ?? Array(Set(devices.map(Pointers.kind))).sorted()
        guard now != kinds else { return }
        kinds = now
        record("pointers", ["attached": now.joined(separator: ",")])
        onChange()
    }

    private static func kind(_ d: IOHIDDevice) -> String {
        let name = (IOHIDDeviceGetProperty(d, kIOHIDProductKey as CFString) as? String ?? "").lowercased()
        let touch = IOHIDDeviceConformsTo(d, UInt32(kHIDPage_Digitizer), UInt32(kHIDUsage_Dig_TouchPad))
        return touch || name.contains("trackpad") || name.contains("touchpad") ? "trackpad" : "mouse"
    }
}

/// `window.anyshapeShell` in every page (shell/native.js reads it): the devices and the settings.
func shellState() -> String {
    let state: [String: Any] = ["pointers": Pointers.shared.kinds, "settings": Settings.page, "menus": menuRows()]
    let json = (try? JSONSerialization.data(withJSONObject: state, options: .sortedKeys)) ?? Data("{}".utf8)
    return "window.anyshapeShell = \(String(decoding: json, as: UTF8.self));"
}

// MARK: - one window per project

final class ProjectWindow: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate,
                           WKScriptMessageHandler, WKDownloadDelegate {
    let dir: URL
    let daemon: Daemon
    let window: NSWindow
    let web: WKWebView
    private(set) var endpoint: Daemon.Endpoint?
    var onClose: (ProjectWindow) -> Void = { _ in }
    var sheet: Bool  // load the page with the materials sheet open
    /// The address `anyshape open` gave, for a daemon this app did not start and never stops. Such a
    /// window reads nothing under `dir`.
    private(set) var page: URL?
    private var titleWatch: NSKeyValueObservation?

    init(dir: URL, sheet: Bool = false, page: URL? = nil, endpoint: Daemon.Endpoint? = nil) {
        self.dir = dir
        self.sheet = sheet
        self.page = page
        self.endpoint = endpoint
        daemon = Daemon(dir: dir)
        let config = WKWebViewConfiguration()
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1400, height: 900), configuration: config)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()
        // ponytail: `drawsBackground` is WebKit's unpublished key, the one way to avoid a white flash
        // before the page paints. If a release drops it, KVC throws at launch; use the public
        // `underPageBackgroundColor` alone then (a brief flash).
        web.setValue(false, forKey: "drawsBackground")
        web.underPageBackgroundColor = canvas
        web.isInspectable = true
        // ponytail: a window behind others stops the page's animation frames, so a snapshot would show
        // a stale 3D view. Only with the snapshot hook set, WebKit's unpublished switch keeps it drawing.
        // If a release drops it, the guard skips it and hidden-window snapshots go stale again.
        if !(env["ANYSHAPE_MACOS_SHOT"] ?? "").isEmpty,
           web.responds(to: Selector(("_setWindowOcclusionDetectionEnabled:"))) {
            web.setValue(false, forKey: "windowOcclusionDetectionEnabled")
        }
        web.navigationDelegate = self
        web.uiDelegate = self
        // window.webkit.messageHandlers.anyshape.postMessage({op: "open"|"reveal", path}) for a file
        // under out/; removed when the window closes, which breaks the retain cycle.
        web.configuration.userContentController.add(self, name: "anyshape")
        tellPage()
        // The page names itself "NAME - Any Shape": the Window menu and the window switcher use NAME.
        titleWatch = web.observe(\.title) { [weak self] web, _ in
            if let t = web.title, t.hasSuffix(" - Any Shape") { self?.window.title = String(t.dropLast(12)) }
        }
        window.titlebarAppearsTransparent = true
        window.backgroundColor = canvas
        window.title = page == nil ? ProjectWindow.name(of: dir) : dir.lastPathComponent
        window.subtitle = (dir.deletingLastPathComponent().path as NSString).abbreviatingWithTildeInPath
        // The folder's icon in the title bar: drag it, or Command click the name for the folders above.
        // An attached window goes without: the icon reads the folder.
        window.representedURL = page == nil ? dir : nil
        window.tabbingIdentifier = "project"  // Window > Merge All Windows, and the system's tab preference
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 640, height: 420)
        window.contentView = web
        window.makeFirstResponder(web)  // keys reach the page without a click first
        window.delegate = self
        window.center()
        if remember && isolated == nil { window.setFrameAutosaveName("project " + dir.path) }
        window.makeKeyAndOrderFront(nil)
        record("window", ["id": window.windowNumber, "project": dir.path, "attached": page == nil ? 0 : 1])
        daemon.onExit = { [weak self] msg in
            guard let self, self.endpoint != nil else { return }  // while starting, connect reports it
            guard let msg else { self.stopped(); return }
            self.endpoint = nil
            self.fail(msg + " Reload starts it again.")
        }
        connect()
    }

    /// Hand the page `window.anyshapeShell`: to the one open now, and to each it loads from here on.
    func tellPage() {
        let c = web.configuration.userContentController
        c.removeAllUserScripts()
        c.addUserScript(WKUserScript(source: shellState(), injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web.evaluateJavaScript(shellState() + " window.dispatchEvent(new Event('anyshape-shell'))")
    }

    static func name(of dir: URL) -> String {
        if let data = try? Data(contentsOf: dir.appendingPathComponent("anyshape.json")),
           let j = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let n = j["name"] as? String, !n.isEmpty { return n }
        return dir.lastPathComponent
    }

    private var tries = 0  // which connect() a late timer belongs to

    func connect() {
        if let page, let e = endpoint {
            var c = URLComponents(url: page, resolvingAgainstBaseURL: false)!
            c.queryItems = (c.queryItems ?? []).filter { $0.name != "sheet" }
                + (sheet ? [URLQueryItem(name: "sheet", value: "1")] : [])
            follow(e)
            web.load(URLRequest(url: c.url!))
            return
        }
        tries += 1
        let n = tries
        // A start that takes long is usually macOS asking for folder access, or a first kernel load.
        DispatchQueue.main.asyncAfter(deadline: .now() + startNotice) { [weak self] in
            guard let self, self.tries == n, self.endpoint == nil, !self.failed else { return }
            self.show("Starting \(self.window.title)", color: "var(--fg)",
                      "If macOS asks to allow access to this folder, allow it.")
            record("page", ["waiting": 1])
        }
        daemon.connect { [weak self] r in
            guard let self, self.window.isVisible || self.window.isMiniaturized else { return }
            self.tries += 1
            switch r {
            case .success(let e):
                self.endpoint = e
                self.follow(e)
                var c = URLComponents(string: "http://127.0.0.1:\(e.port)/")!
                c.queryItems = [URLQueryItem(name: "token", value: e.token)]
                    + (self.sheet ? [URLQueryItem(name: "sheet", value: "1")] : [])
                self.web.load(URLRequest(url: c.url!))
            case .failure(let err):
                self.fail(err.localizedDescription)
            }
        }
    }

    /// Point this window at the address of the project's daemon, restarted elsewhere since.
    func attach(_ u: URL, _ e: Daemon.Endpoint) {
        page = u
        endpoint = e
        failed = false
        connect()
    }

    private var exitWatch: DispatchSourceProcess?

    /// Learn when a daemon this app did not start ends (a child reports through `onExit`): no polling.
    private func follow(_ e: Daemon.Endpoint) {
        exitWatch?.cancel()
        exitWatch = nil
        guard e.pid > 0, !daemon.started(e.pid) else { return }
        let w = DispatchSource.makeProcessSource(identifier: e.pid, eventMask: .exit, queue: .main)
        w.setEventHandler { [weak self] in
            guard let self, self.endpoint?.pid == e.pid else { return }  // moved to another since
            self.stopped()
        }
        w.resume()
        exitWatch = w
    }

    /// The project's process was told to stop: the window says so and offers to start it again, rather
    /// than show a page that no longer answers or take the window away.
    private func stopped() {
        exitWatch?.cancel()
        exitWatch = nil
        endpoint = nil
        failed = true
        show("The project stopped", color: "var(--fg)", "", button: "Start again")
        record("page", ["stopped": 1])
    }

    /// Reload: reattach (or restart) the daemon, then load its page again. Once a daemon started elsewhere
    /// has stopped, starting the project is this window's to do, from its folder.
    func reload() {
        if endpoint == nil { page = nil }
        if page == nil { endpoint = nil }
        failed = false
        connect()
    }

    private var failed = false

    func fail(_ msg: String) {
        let tail = page != nil ? "" : (try? String(contentsOf: daemon.log, encoding: .utf8)).map { String($0.suffix(4000)) } ?? ""
        failed = true
        show(msg, color: "#e5534b", tail)
        record("page", ["error": msg])
    }

    /// A page of the app's own in place of the daemon's: a heading, grey text under it, and a button that
    /// starts the project.
    func show(_ head: String, color: String, _ text: String, button: String? = nil) {
        let esc = { (s: String) in
            s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        }
        web.loadHTMLString("""
            <meta charset="utf-8"><style>\(StartWindow.style)</style><body style="padding:24px 32px">\
            <h3 style="color:\(color);font-weight:600">\(esc(head))</h3>\
            <pre style="color:var(--muted);white-space:pre-wrap">\(esc(text))</pre>
            \(button.map { """
                <button autofocus onclick="this.disabled=true;\
                webkit.messageHandlers.anyshape.postMessage({op:'start'})">\(esc($0))</button>
                """ } ?? "")
            """, baseURL: nil)
    }

    /// Send a verb to the daemon, exactly as an agent would type it.
    func run(_ argv: [String]) {
        guard let e = endpoint else { NSSound.beep(); return }
        DispatchQueue.global(qos: .userInitiated).async {
            let r = Daemon.request(e, "/api/cmd", body: ["argv": argv, "json": false], timeout: 3600)
            var code = -1
            var why: String?
            if let r, r.status == 200, let j = try? JSONSerialization.jsonObject(with: r.data) as? [String: Any] {
                code = (j["code"] as? NSNumber)?.intValue ?? -1
                why = (j["err"] as? String)?.split(separator: "\n").first.map(String.init)
            }
            DispatchQueue.main.async {
                record("cmd", ["argv": argv.joined(separator: " "), "code": code])
                if code < 0 { NSSound.beep() }
                if code > 0, let m = why { self.say(m, "error") }
            }
        }
    }

    /// What the page last said: the actions that apply now, and those in use, checked in the menus.
    private(set) var applies: Set<String> = []
    private(set) var marked: Set<String> = []

    /// Run an action of the page's registry, as its button does.
    func act(_ id: String) { script("anyshape.act(id)", ["id": id]) }

    /// Run a line of the page's own script, for a window control that is not an action.
    func script(_ js: String, _ values: [String: Any] = [:]) {
        guard endpoint != nil else { NSSound.beep(); return }
        web.callAsyncJavaScript(js, arguments: values, in: nil, in: .page) { r in
            if case .failure(let e) = r { record("script", ["js": js, "error": e.localizedDescription]); NSSound.beep() }
        }
    }

    func say(_ text: String, _ kind: String = "info") {
        record("say", ["text": text, "kind": kind])
        web.callAsyncJavaScript("window.anyshape?.toast?.(text, kind)", arguments: ["text": text, "kind": kind], in: nil, in: .page)
    }

    /// Is a text field of the page focused, or text of it marked? Then the standard items belong to the text.
    func editingText(_ then: @escaping (Bool) -> Void) {
        web.evaluateJavaScript("""
            (() => { const a = document.activeElement;
              return !!a && a.type !== 'range' && (a.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))
                || String(getSelection() || '') !== ''; })()
            """) { v, _ in then((v as? Bool) ?? false) }
    }

    /// Paint the title bar the colour of the page's top: `<meta name="theme-color">`, else the
    /// page background.
    func matchTitleBar() {
        web.evaluateJavaScript("""
            (() => { const m = document.querySelector('meta[name="theme-color"]');
              if (m && m.content) return m.content;
              return getComputedStyle(document.body).backgroundColor; })()
            """) { [weak self] v, _ in
            guard let self, let s = v as? String, let c = parseColor(s) else { return }
            self.window.backgroundColor = c
            self.web.underPageBackgroundColor = c
        }
    }

    // MARK: window

    private var covered = Date.distantPast

    /// Keep a picture of the model for the start window: some seconds after the page loads, then each
    /// time the person turns to something else.
    func cover() {
        guard remember, endpoint != nil, window.isVisible, covered.timeIntervalSinceNow < -5 else { return }
        covered = Date()
        web.evaluateJavaScript("""
            (() => { const r = document.getElementById('viewport')?.getBoundingClientRect();
              return r && r.width > 50 && r.height > 50 ? [r.x, r.y, r.width, r.height] : null; })()
            """) { [weak self] v, _ in
            guard let self, let r = v as? [Double], r.count == 4 else { return }
            let c = WKSnapshotConfiguration()
            c.rect = NSRect(x: r[0], y: r[1], width: r[2], height: r[3])
            c.snapshotWidth = 480
            self.web.takeSnapshot(with: c) { img, _ in
                guard let tiff = img?.tiffRepresentation, let jpg = NSBitmapImageRep(data: tiff)?
                    .representation(using: .jpeg, properties: [.compressionFactor: 0.8]) else { return }
                let f = Covers.file(self.dir)
                try? FileManager.default.createDirectory(at: f.deletingLastPathComponent(), withIntermediateDirectories: true)
                if (try? jpg.write(to: f)) != nil { record("cover", ["project": self.dir.path]) }
            }
        }
    }

    func windowDidResignKey(_ n: Notification) { cover() }

    func windowWillClose(_ n: Notification) {
        exitWatch?.cancel()
        web.stopLoading()
        web.configuration.userContentController.removeScriptMessageHandler(forName: "anyshape")
        viewers.forEach { $0.close() }
        let d = daemon
        DispatchQueue.global().async { d.stop() }
        onClose(self)
    }

    // MARK: page

    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        matchTitleBar()
        guard let e = endpoint, w.url?.port == e.port else { return }
        record("page", ["port": e.port])
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in self?.cover() }
        if let keys = env["ANYSHAPE_MACOS_PRESS"], !keys.isEmpty {  // drive the menu by its shortcuts
            let wait = Double(env["ANYSHAPE_MACOS_PRESS_DELAY"] ?? "") ?? 0
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
                keys.split(separator: " ").forEach { self.press(String($0)) }
            }
        }
        if let path = env["ANYSHAPE_MACOS_SHOT"], !path.isEmpty {
            let wait = Double(env["ANYSHAPE_MACOS_SHOT_DELAY"] ?? "") ?? 0.8
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) { self.shot(to: URL(fileURLWithPath: path)) }
        }
    }

    /// Press a shortcut such as `cmd+b` or `shift+cmd+z` on the main menu, as a hand would.
    /// `menu:cmd+k` chooses the menu item, as a click would, without the page seeing a key.
    /// `button` clicks the one on a page of the app's own; `copy:PATH`, `rename:NAME` and `tab:PATH`
    /// (the tab bar's +) answer the panels those open; `item:ID` chooses an action's menu item and records
    /// its mark; `set:KEY=VALUE` picks in Settings.
    func press(_ name: String) {
        if name == "button" {
            web.evaluateJavaScript("document.querySelector('button').click()")
            return
        }
        if let to = name.range(of: ":").map({ String(name[$0.upperBound...]) }), let app = NSApp.delegate as? App {
            if name.hasPrefix("copy:") { app.copy(self, to: URL(fileURLWithPath: to)); return }  // past the panel
            if name.hasPrefix("rename:") { app.rename(self, to: to); return }
            if name.hasPrefix("item:") {  // choose a registry action's item, as a click would, then say its mark
                let items = (NSApp.mainMenu?.items ?? []).flatMap { $0.submenu?.items ?? [] }
                guard let m = items.first(where: { ($0.representedObject as? Choice)?.item.act == to }) else { return }
                m.menu?.performActionForItem(at: m.menu!.index(of: m))
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                    m.menu?.update()
                    record("item", ["act": to, "title": m.title, "checked": m.state == .on ? 1 : 0, "enabled": m.isEnabled ? 1 : 0])
                }
                return
            }
            if name.hasPrefix("set:"), let eq = to.firstIndex(of: "=") {
                Settings.set(String(to[..<eq]), String(to[to.index(after: eq)...]))
                return
            }
            if name.hasPrefix("tab:") { app.newWindowForTab(window); app.open(URL(fileURLWithPath: to)); return }
        }
        var mods: NSEvent.ModifierFlags = []
        let menuOnly = name.hasPrefix("menu:")
        let parts = name.dropFirst(menuOnly ? 5 : 0).split(separator: "+").map(String.init)
        for m in parts.dropLast() {
            mods.insert(["cmd": .command, "shift": .shift, "opt": .option, "ctrl": .control][m] ?? [])
        }
        let last = parts.last ?? ""
        let key = mods.contains(.shift) ? last.uppercased() : last
        guard let ev = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: mods, timestamp: 0,
                                        windowNumber: window.windowNumber, context: nil, characters: key,
                                        charactersIgnoringModifiers: key, isARepeat: false, keyCode: 0)
        else { return }
        // AppKit's order for a key equivalent: the window first (the page sees it and may keep it; WebKit
        // sends back what the page leaves), then the menu.
        // ponytail: with a text field focused, a made-up event sent to WebKit can stall in text input or
        // never come back, so it goes to the menu, where a real one ends up once the page leaves it.
        // Upgrade: post real events with CGEvent, which needs the accessibility permission.
        editingText { [weak self] text in
            guard let self else { return }
            let handled = (!menuOnly && !text && self.window.performKeyEquivalent(with: ev))
                || NSApp.mainMenu?.performKeyEquivalent(with: ev) == true
            record("press", ["key": name, "handled": handled ? 1 : 0])
        }
    }

    func shot(to url: URL) { picture(of: window, web, to: url) }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if a.shouldPerformDownload { decisionHandler(.download); return }
        if let u = a.request.url, ["http", "https", "mailto"].contains(u.scheme ?? ""),
           !["127.0.0.1", "localhost"].contains(u.host ?? "") {
            NSWorkspace.shared.open(u)  // supplier links and the like open in the browser
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(r.canShowMIMEType ? .allow : .download)
    }

    /// A page the window opens in a new tab (a drawing, the report) gets a plain window of its own;
    /// anything off this machine opens in the browser.
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction,
                 windowFeatures f: WKWindowFeatures) -> WKWebView? {
        guard let u = a.request.url else { return nil }
        if ["http", "https", "mailto"].contains(u.scheme ?? ""), !["127.0.0.1", "localhost"].contains(u.host ?? "") {
            NSWorkspace.shared.open(u)
            return nil
        }
        let v = WKWebView(frame: NSRect(x: 0, y: 0, width: 1000, height: 760), configuration: c)
        v.navigationDelegate = self
        let win = NSWindow(contentRect: v.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                           backing: .buffered, defer: false)
        win.isReleasedWhenClosed = false
        win.title = window.title
        win.contentView = v
        win.cascadeTopLeft(from: NSPoint(x: window.frame.minX + 24, y: window.frame.maxY - 24))
        win.makeKeyAndOrderFront(nil)
        viewers.removeAll { !$0.isVisible && !$0.isMiniaturized }  // bounded by what is open
        viewers.append(win)
        return v
    }

    private var viewers: [NSWindow] = []

    // MARK: files and downloads

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard m.frameInfo.isMainFrame, m.webView === web, let body = m.body as? [String: Any],
              let op = body["op"] as? String else { return }
        if op == "start" {
            if endpoint == nil { reload() }
            return
        }
        if op == "actions" {
            if let rows = body["list"] as? [[String: String]] { (NSApp.delegate as? App)?.list(rows) }
            if let on = body["on"] as? [String] { applies = Set(on); marked = Set(body["marked"] as? [String] ?? []) }
            return
        }
        if op == "menu", let title = body["title"] as? String, menuRows().contains(where: { $0["title"] == title }) {
            record("menu", ["chosen": title])
            (NSApp.delegate as? App)?.chooseItem(title)
            return
        }
        guard let rel = body["path"] as? String else { return }
        // An attached window checks the path by its text alone: it may not read the folder.
        let local = page == nil
        let out = local ? dir.appendingPathComponent("out").resolvingSymlinksInPath() : dir.appendingPathComponent("out")
        var f = out.appendingPathComponent(rel).standardizedFileURL
        if local { f = f.resolvingSymlinksInPath() }
        guard ["open", "reveal"].contains(op), f.path.hasPrefix(out.standardizedFileURL.path + "/"),
              !local || FileManager.default.fileExists(atPath: f.path) else {
            record("file", ["op": op, "path": rel, "refused": 1])
            NSSound.beep()
            return
        }
        record("file", ["op": op, "path": rel])
        if env["ANYSHAPE_MACOS_DRY"] == "1" { return }
        if op == "open" { NSWorkspace.shared.open(f) } else { NSWorkspace.shared.activateFileViewerSelecting([f]) }
    }

    func webView(_ w: WKWebView, navigationAction a: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }
    func webView(_ w: WKWebView, navigationResponse r: WKNavigationResponse, didBecome d: WKDownload) {
        d.delegate = self
    }

    /// Downloads land in ~/Downloads under a free name, then show in the Finder.
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let fm = FileManager.default
        let dir = fm.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let base = (name as NSString).deletingPathExtension, ext = (name as NSString).pathExtension
        var url = dir.appendingPathComponent(name)
        var n = 2
        while fm.fileExists(atPath: url.path) {
            url = dir.appendingPathComponent(ext.isEmpty ? "\(base) \(n)" : "\(base) \(n).\(ext)")
            n += 1
        }
        downloads[ObjectIdentifier(d)] = url
        completionHandler(url)
    }

    private var downloads: [ObjectIdentifier: URL] = [:]

    func downloadDidFinish(_ d: WKDownload) {
        if let url = downloads.removeValue(forKey: ObjectIdentifier(d)) {
            record("download", ["path": url.path])
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    func download(_ d: WKDownload, didFailWithError e: Error, resumeData: Data?) {
        downloads.removeValue(forKey: ObjectIdentifier(d))
        NSSound.beep()
    }

    func webViewDidClose(_ w: WKWebView) { window.close() }

    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { w.reload() }

    /// The daemon's page did not load: it stopped, or the address is old.
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        let err = e as NSError  // a link sent to the browser or a download also ends a navigation: not those
        guard w === web, err.domain == NSURLErrorDomain, err.code != NSURLErrorCancelled, let port = endpoint?.port
        else { return }
        fail("Nothing answers at 127.0.0.1:\(port). " + (page == nil ? "Reload starts it again."
            : "Run anyshape open again."))
    }

    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "OK")
        a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = p.allowsMultipleSelection
        panel.canChooseDirectories = p.allowsDirectories
        panel.directoryURL = dir
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }
}

/// `#rrggbb` or `rgb(r, g, b)` / `rgba(r, g, b, a)` with a visible alpha.
func parseColor(_ s: String) -> NSColor? {
    let t = s.trimmingCharacters(in: .whitespaces).lowercased()
    if t.hasPrefix("#"), t.count == 7, let v = Int(t.dropFirst(), radix: 16) {
        return NSColor(srgbRed: CGFloat(v >> 16 & 255) / 255, green: CGFloat(v >> 8 & 255) / 255,
                       blue: CGFloat(v & 255) / 255, alpha: 1)
    }
    guard t.hasPrefix("rgb"), let open = t.firstIndex(of: "("), let close = t.lastIndex(of: ")") else { return nil }
    let n = t[t.index(after: open)..<close].split(whereSeparator: { $0 == "," || $0 == " " || $0 == "/" })
        .compactMap { Double($0) }
    guard n.count >= 3, n.count == 3 || n[3] > 0.5 else { return nil }
    return NSColor(srgbRed: n[0] / 255, green: n[1] / 255, blue: n[2] / 255, alpha: 1)
}

/// A PNG of a window drawn by the app itself: the frame (title bar) from AppKit, the page from WebKit.
/// Needs no screen recording permission, unlike `screencapture -l`.
func picture(of window: NSWindow, _ web: WKWebView? = nil, to url: URL) {
    guard let web else { write(window, nil, to: url); return }
    web.takeSnapshot(with: nil) { page, _ in if let page { write(window, (page, web), to: url) } }
}

private func write(_ window: NSWindow, _ content: (page: NSImage, web: WKWebView)?, to url: URL) {
    guard let frame = window.contentView?.superview else { return }
    let b = frame.bounds
    guard let rep = frame.bitmapImageRepForCachingDisplay(in: b) else { return }
    frame.cacheDisplay(in: b, to: rep)
    let img = NSImage(size: b.size)
    img.addRepresentation(rep)
    if let (page, web) = content {
        img.lockFocus()
        page.draw(in: web.convert(web.bounds, to: frame))
        img.unlockFocus()
    }
    guard let tiff = img.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?
        .representation(using: .png, properties: [:]) else { return }
    try? png.write(to: url)
    record("shot", ["path": url.path, "w": Int(b.width), "h": Int(b.height),
                    "visible": window.occlusionState.contains(.visible) ? 1 : 0])
}

/// Pictures of recent projects, kept in the caches folder, one each and none for a project no longer recent.
enum Covers {
    static let folder = env["ANYSHAPE_DEFAULTS"].flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: $0 + ".covers") }
        ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent((Bundle.main.bundleIdentifier ?? "local.anyshape.app") + "/covers")

    static func file(_ dir: URL) -> URL {
        let h = windowKey(dir).utf8.reduce(UInt64(0xcbf29ce484222325)) { ($0 ^ UInt64($1)) &* 0x100000001b3 }  // FNV-1a
        return folder.appendingPathComponent(String(h, radix: 16) + ".jpg")
    }

    static func keep(_ recent: [String]) {
        let wanted = Set(recent.map { file(URL(fileURLWithPath: $0)).lastPathComponent })
        for f in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        where f.pathExtension == "jpg" && !wanted.contains(f.lastPathComponent) { try? FileManager.default.removeItem(at: f) }
    }
}

// MARK: - the start window

/// What a project can start from, as `anyshape new --list` says it: asked once, the first time it is needed.
struct Template { let name: String, about: String, example: String? }

enum Templates {
    private(set) static var all: [Template] = []
    private static var waiting: [() -> Void] = []

    static func load(_ done: @escaping () -> Void) {
        if !all.isEmpty { done(); return }
        waiting.append(done)
        guard waiting.count == 1 else { return }
        DispatchQueue.global(qos: .userInitiated).async {
            let r = anyshape(["--json", "new", "--list"])
            let rows = r.out.split(separator: "\n").compactMap {
                try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
            }
            let found = rows.compactMap { j -> Template? in
                guard let n = j["name"] as? String, let a = j["about"] as? String else { return nil }
                return Template(name: n, about: a, example: j["example"] as? String)
            }
            DispatchQueue.main.async {
                all = found
                let w = waiting
                waiting = []
                w.forEach { $0() }
            }
        }
    }

    static func picture(_ t: Template) -> URL? {
        let root = carried == nil ? URL(fileURLWithPath: repoRoot)
            : Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/app")
        return t.example.map { root.appendingPathComponent("docs/img/\($0).png") }
    }
}

/// Shown while no project is open: the recent projects with their pictures, the examples, New and Open.
final class StartWindow: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
    let window: NSWindow
    private let web: WKWebView
    private unowned let app: App

    init(app: App) {
        self.app = app
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 880, height: 600))
        window = NSWindow(contentRect: web.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()
        web.setValue(false, forKey: "drawsBackground")
        web.configuration.userContentController.add(self, name: "start")
        web.navigationDelegate = self
        window.title = "Any Shape"
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.isExcludedFromWindowsMenu = true
        window.minSize = NSSize(width: 520, height: 360)
        window.contentView = web
        window.center()
    }

    func show() {
        paint()
        window.makeKeyAndOrderFront(nil)
        Templates.load { [weak self] in self?.paint() }
    }

    func shot(to url: URL) { picture(of: window, web, to: url) }

    private func image(_ f: URL?) -> String {
        guard let f, let d = try? Data(contentsOf: f) else { return "" }
        return "data:image/\(f.pathExtension == "png" ? "png" : "jpeg");base64,\(d.base64EncodedString())"
    }

    func paint() {
        let recent = app.recents.map { p -> [String: String] in
            let u = URL(fileURLWithPath: p)
            return ["path": p, "name": u.lastPathComponent, "image": image(Covers.file(u)),
                    "note": (u.deletingLastPathComponent().path as NSString).abbreviatingWithTildeInPath]
        }
        let examples = Templates.all.filter { $0.example != nil }.map { t in
            ["from": t.name, "name": Registry.titled(t.name), "note": t.about, "image": image(Templates.picture(t))]
        }
        window.backgroundColor = canvas
        let data = (try? JSONSerialization.data(withJSONObject: ["recent": recent, "examples": examples])) ?? Data("{}".utf8)
        let json = String(decoding: data, as: UTF8.self).replacingOccurrences(of: "</", with: "<\\/")
        web.loadHTMLString(StartWindow.page.replacingOccurrences(of: "DATA", with: json), baseURL: nil)
        record("start", ["recent": recent.count, "pictures": recent.filter { $0["image"] != "" }.count,
                         "examples": examples.filter { $0["image"] != "" }.count])
    }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard let b = m.body as? [String: String] else { return }
        if let p = b["path"], app.recents.contains(p) { app.open(URL(fileURLWithPath: p)) }
        else if let t = b["from"] { app.newProject(from: t) }
        else if b["op"] == "open" { app.openDocument(nil) }
    }

    /// The page is the app's own; a project dropped on it opens, and nothing else loads here.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let u = a.request.url
        decisionHandler(u?.absoluteString == "about:blank" ? .allow : .cancel)
        if let u, u.isFileURL { app.open(u) }
    }

    static let style = """
        :root{color-scheme:light dark;--bg:#22272e;--card:#2d333b;--line:#444c56;--fg:#adbac7;--strong:#cdd9e5;--muted:#768390;--go:#316dca}
        @media (prefers-color-scheme:light){:root{--bg:#fff;--card:#f6f8fa;--line:#d1d9e0;--fg:#1f2328;--strong:#1f2328;--muted:#59636e;--go:#0969da}}
        body{margin:0;background:var(--bg);color:var(--fg);font:13px -apple-system,sans-serif}
        button{font:inherit;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:6px;padding:5px 14px}
        button.go{background:var(--go);border-color:var(--go);color:#fff}
        """

    static let page = """
        <!doctype html><meta charset="utf-8"><style>\(style)
        main{padding:8px 28px 28px;user-select:none;-webkit-user-select:none;cursor:default}
        header{display:flex;gap:8px;margin-bottom:20px} h2{font-size:13px;font-weight:600;color:var(--strong);margin:20px 0 10px}
        .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:14px}
        .card{padding:0;text-align:left;overflow:hidden;display:block;border-radius:8px}
        .card:hover,.card:focus-visible{border-color:#539bf5;outline:none}
        .pic{height:112px;background:#22272e center/cover no-repeat;border-bottom:1px solid var(--line)}
        .text{padding:8px 10px 10px} .text b,.text span{display:block;overflow:hidden;text-overflow:ellipsis}
        .text b{font-weight:600;color:var(--strong);white-space:nowrap} .text span{color:var(--muted);font-size:11px;margin-top:2px}
        </style><main><header><button class="go" id="new">New Project</button><button id="open">Open...</button></header></main><script>
        const data = DATA, main = document.querySelector('main');
        const post = (m) => webkit.messageHandlers.start.postMessage(m);
        document.getElementById('new').onclick = () => post({from: 'scene'});
        document.getElementById('open').onclick = () => post({op: 'open'});
        for (const [title, list] of [['Recent', data.recent], ['Start from an example', data.examples]]) {
          if (!list?.length) continue;
          const grid = Object.assign(document.createElement('div'), {className: 'grid'});
          for (const x of list) {
            const card = Object.assign(document.createElement('button'), {className: 'card', title: x.path || x.note});
            const pic = Object.assign(document.createElement('div'), {className: 'pic'}), text = Object.assign(document.createElement('div'), {className: 'text'});
            if (x.image) pic.style.backgroundImage = `url(${x.image})`;
            text.append(Object.assign(document.createElement('b'), {textContent: x.name}), Object.assign(document.createElement('span'), {textContent: x.note}));
            card.append(pic, text);
            card.onclick = () => post(x.path ? {path: x.path} : {from: x.from});
            grid.append(card);
          }
          main.append(Object.assign(document.createElement('h2'), {textContent: title}), grid);
        }
        </script>
        """
}

// MARK: - the Settings window

final class SettingsWindow: NSObject {
    let window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 420, height: 220), styleMask: [.titled, .closable],
                         backing: .buffered, defer: false)
    /// Each choice: the setting's key, its label, and what it can be.
    static let rows: [(key: String, label: String, options: [(String, Any)])] = [
        ("units", "Units shown", [("Millimetres", "mm"), ("Inches", "inch")]),
        ("snap", "Snap in a new project", [("Off", 0.0), ("0.1 mm", 0.1), ("0.25 mm", 0.25), ("0.5 mm", 0.5), ("1 mm", 1.0), ("2 mm", 2.0), ("5 mm", 5.0)]),
        ("input", "Pointing device", [("Automatic", "automatic"), ("Trackpad", "trackpad"), ("Mouse", "mouse")]),
        ("appearance", "Appearance", [("Dark", "dark"), ("Light", "light"), ("As the system", "system")]),
    ]
    private let folder = NSPopUpButton()

    override init() {
        super.init()
        window.title = "Settings"
        window.isReleasedWhenClosed = false
        window.hidesOnDeactivate = false
        let label = { (t: String) in NSTextField(labelWithString: t + ":") }
        var views: [[NSView]] = SettingsWindow.rows.enumerated().map { n, r in
            let p = NSPopUpButton()
            p.addItems(withTitles: r.options.map(\.0))
            let now = Settings.page[r.key] as? NSObject
            p.selectItem(at: r.options.firstIndex { ($0.1 as? NSObject) == now } ?? 0)
            p.tag = n
            p.target = self
            p.action = #selector(picked(_:))
            p.setAccessibilityLabel(r.label)
            return [label(r.label), p]
        }
        folder.target = self
        folder.action = #selector(folderPicked(_:))
        folder.setAccessibilityLabel("New projects go in")
        paintFolder()
        views.append([label("New projects go in"), folder])
        let grid = NSGridView(views: views)
        grid.rowSpacing = 10
        grid.column(at: 0).xPlacement = .trailing
        grid.rowAlignment = .firstBaseline
        grid.translatesAutoresizingMaskIntoConstraints = false
        let v = NSView()
        v.addSubview(grid)
        NSLayoutConstraint.activate([
            grid.topAnchor.constraint(equalTo: v.topAnchor, constant: 20), grid.bottomAnchor.constraint(equalTo: v.bottomAnchor, constant: -20),
            grid.leadingAnchor.constraint(equalTo: v.leadingAnchor, constant: 28), grid.trailingAnchor.constraint(equalTo: v.trailingAnchor, constant: -28),
        ])
        window.contentView = v
        window.setContentSize(v.fittingSize)
        window.center()
    }

    @objc private func picked(_ p: NSPopUpButton) {
        let r = SettingsWindow.rows[p.tag]
        Settings.set(r.key, r.options[p.indexOfSelectedItem].1)
    }

    private func paintFolder() {
        folder.removeAllItems()
        folder.addItems(withTitles: [FileManager.default.displayName(atPath: Settings.folder.path), "Other..."])
        folder.item(at: 0)?.image = NSWorkspace.shared.icon(forFile: Settings.folder.path)
        folder.item(at: 0)?.image?.size = NSSize(width: 16, height: 16)
        folder.item(at: 0)?.toolTip = Settings.folder.path
        folder.selectItem(at: 0)
    }

    @objc private func folderPicked(_ p: NSPopUpButton) {
        guard p.indexOfSelectedItem == 1 else { return }
        let o = NSOpenPanel()
        (o.canChooseDirectories, o.canChooseFiles, o.canCreateDirectories, o.prompt) = (true, false, true, "Choose")
        o.directoryURL = Settings.folder
        o.beginSheetModal(for: window) { [weak self] in
            if $0 == .OK, let u = o.url { Settings.folder = u }
            self?.paintFolder()
        }
    }
}

// MARK: - the menu

/// A menu entry: title, key, and what it does: an action of the page's registry (shell/commands.js), a
/// verb for the daemon, a script for the page or an AppKit action. `text` is what the same item does
/// while a text field has the focus.
struct Item {
    var title: String
    var key: String = ""
    var mods: NSEvent.ModifierFlags = []
    var act: String?
    var verb: [String]?
    var js: String?
    var action: Selector?
    var text: Selector?
    var hidden = false  // a second key for the item above it

    static func verb(_ t: String, _ k: String, _ m: NSEvent.ModifierFlags = .command, _ argv: [String]) -> Item {
        Item(title: t, key: k, mods: m, verb: argv)
    }
    static func act(_ t: String, _ k: String, _ m: NSEvent.ModifierFlags = .command, _ s: Selector) -> Item {
        Item(title: t, key: k, mods: m, action: s)
    }
    static func js(_ t: String, _ k: String = "", _ m: NSEvent.ModifierFlags = .command, _ script: String) -> Item {
        Item(title: t, key: k, mods: m, js: script)
    }
    /// A standard item of every Mac: the registry's action `id`, or in a text field the text's own.
    static func edit(_ t: String, _ k: String, _ m: NSEvent.ModifierFlags = .command, _ id: String?, _ text: Selector?) -> Item {
        Item(title: t, key: k, mods: m, act: id, text: text)
    }
}

/// What a menu item of the page carries: `App.choose` does it.
final class Choice: NSObject {
    let item: Item
    init(_ item: Item) { self.item = item }
}

let separator = Item(title: "-")

/// The page's actions as it last listed them, each {id, label, key}: kept, so a launch with no
/// project open has every item in its menus and the Help search finds it.
enum Registry {
    static let key = "AnyShapeActions"
    static var rows = defaults.array(forKey: key) as? [[String: String]] ?? []

    static func item(_ id: String) -> Item? {
        guard let r = rows.first(where: { $0["id"] == id }), let label = r["label"] else { return nil }
        let (key, mods) = keys(r["key"] ?? "")
        return Item(title: titled(label), key: key, mods: mods, act: id)
    }

    /// "Shift Cmd Z", "Ctrl H", "Shift I", "Delete", "/" as a menu writes them.
    static func keys(_ spec: String) -> (String, NSEvent.ModifierFlags) {
        var parts = spec.split(separator: " ").map(String.init)
        guard let last = parts.popLast() else { return ("", []) }
        var mods: NSEvent.ModifierFlags = []
        for p in parts { mods.insert(["Cmd": .command, "Shift": .shift, "Ctrl": .control, "Alt": .option][p] ?? []) }
        let named = ["Delete": "\u{8}", "Backspace": "\u{8}", "Enter": "\r", "Escape": "\u{1b}", "Space": " "]
        return (named[last] ?? (last.count == 1 ? last.lowercased() : ""), mods)
    }

    /// Menu items are titled: "Look straight at the selected face" is "Look Straight at the Selected Face".
    static func titled(_ s: String) -> String {
        let small: Set = ["a", "an", "the", "to", "at", "of", "or", "and", "in", "on", "by", "for", "from"]
        return s.split(separator: " ").enumerated().map { i, w in
            i > 0 && small.contains(String(w)) ? String(w) : w.prefix(1).uppercased() + w.dropFirst()
        }.joined(separator: " ")
    }
}

/// Where the registry's actions go. One it gains later, and that nobody placed here, goes under Tools.
let places: [String: [[String]]] = [
    "Edit": [["group", "ungroup"], ["align", "drop", "lock"], ["hole", "solid"]],
    "View": [["fit", "iso", "front", "top", "right", "normal"], ["section", "explode", "glass"], ["hide", "showAll", "isolate"], ["inputAuto", "inputTrackpad", "inputMouse"]],
    "Insert": [["sketch-rect", "sketch-circle", "sketch-poly"], ["library"], ["note"]],
]

func menus() -> [(String, [Item])] {
    let shift: NSEvent.ModifierFlags = [.command, .shift]
    let opt: NSEvent.ModifierFlags = [.command, .option]
    var used: Set<String> = []
    func placed(_ menu: String) -> [Item] {
        (places[menu] ?? []).map { $0.compactMap(Registry.item) }.filter { !$0.isEmpty }.flatMap { [separator] + $0 }
    }
    var all: [(String, [Item])] = [
        ("Any Shape", [
            .act("About Any Shape", "", [], #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
            separator,
            .act("Settings...", ",", .command, #selector(App.settings(_:))),
            .act("Install Command Line Tool", "", [], #selector(App.installCLI(_:))),
            separator,
            Item(title: "Services"),
            separator,
            .act("Hide Any Shape", "h", .command, #selector(NSApplication.hide(_:))),
            .act("Hide Others", "h", opt, #selector(NSApplication.hideOtherApplications(_:))),
            .act("Show All", "", [], #selector(NSApplication.unhideAllApplications(_:))),
            separator,
            .act("Quit Any Shape", "q", .command, #selector(NSApplication.terminate(_:))),
        ]),
        ("File", [
            .act("New Project...", "n", .command, #selector(App.newProject(_:))),
            .act("Open...", "o", .command, #selector(App.openDocument(_:))),
            Item(title: "Open Recent"),
            separator,
            .act("Close", "w", .command, #selector(NSWindow.performClose(_:))),
            .js("Save", "s", .command, "anyshape.toast('Every change is saved as you make it.', 'info')"),
            .act("Save a Copy...", "s", shift, #selector(App.saveCopy(_:))),
            .act("Rename...", "", [], #selector(App.rename(_:))),
            .act("Show in Finder", "", [], #selector(App.showInFinder(_:))),
            separator,
            .act("Import...", "i", shift, #selector(App.importFile(_:))),
            .js("Export...", "e", .command, "const m = await import('/ui/shell/exportdialog.js'); m.openExport(anyshape)"),
            .verb("Export Every Format", "e", shift, ["export", "--all"]),
            .verb("Drawings", "d", shift, ["draw", "--all"]),
            .verb("Files for a 3D Printer", "p", shift, ["print"]),
            separator,
            .js("Report", "r", opt, "anyshape.writeReport()"),
            .act("Print Report...", "p", .command, #selector(App.printReport(_:))),
        ]),
        ("Edit", [
            .edit("Undo", "z", .command, "undo", Selector(("undo:"))),
            .edit("Redo", "z", shift, "redo", Selector(("redo:"))),
            separator,
            .edit("Cut", "x", .command, "cut", #selector(NSText.cut(_:))),
            .edit("Copy", "c", .command, "copy", #selector(NSText.copy(_:))),
            .edit("Paste", "v", .command, "paste", #selector(NSText.paste(_:))),
            .edit("Duplicate", "d", .command, "duplicate", nil),
            .edit("Delete", "\u{8}", [], "delete", #selector(NSText.delete(_:))),
            .edit("Select All", "a", .command, "selectAll", #selector(NSText.selectAll(_:))),
            separator,
            .edit("Find...", "f", .command, "find", nil),
        ] + placed("Edit")),
        ("View", placed("View").dropFirst() + [
            separator,
            .verb("Zoom In", "+", .command, ["view", "zoom", "in"]),
            Item(title: "Zoom In", key: "=", mods: .command, verb: ["view", "zoom", "in"], hidden: true),
            .verb("Zoom Out", "-", .command, ["view", "zoom", "out"]),
            separator,
            .js("Findings", "1", opt, "anyshape.tab('findings')"),
            .js("Bill of Materials", "2", opt, "anyshape.tab('bom')"),
            .js("Console", "3", opt, "anyshape.tab('console')"),
            .js("Notes", "4", opt, "anyshape.tab('notes')"),
            .js("Materials Sheet", "5", opt, "anyshape.tab('sheet')"),
            .js("Files", "6", opt, "anyshape.tab('files')"),
            separator,
            .act("Reload", "r", .command, #selector(App.reload(_:))),
            .act("Enter Full Screen", "f", [.command, .control], #selector(NSWindow.toggleFullScreen(_:))),
        ]),
        ("Insert", Array(placed("Insert").dropFirst())),
        ("Tools", [
            .js("Command Palette...", "k", .command, "anyshape.palette()"),
            separator,
            .verb("Build", "b", .command, ["build"]),
            .verb("Check", "c", shift, ["check"]),
            .verb("How to Make It", "m", shift, ["make"]),
            .verb("Render", "r", shift, ["render", "--view", "sheet"]),
        ]),
        ("Window", [
            .act("Minimize", "m", .command, #selector(NSWindow.performMiniaturize(_:))),
            .act("Zoom", "", [], #selector(NSWindow.performZoom(_:))),
            separator,
            .act("Projects", "0", opt, #selector(App.showStart(_:))),
            separator,
            .act("Bring All to Front", "", [], #selector(NSApplication.arrangeInFront(_:))),
        ]),
        ("Help", [
            .js("Actions and Keys", "?", .command, "anyshape.palette(true)"),
        ]),
    ]
    for (_, items) in all { used.formUnion(items.compactMap(\.act)) }
    used.formUnion(["import", "help"])  // File > Import and Help > Actions and Keys
    let rest = Registry.rows.compactMap { $0["id"] }.filter { !used.contains($0) }.compactMap(Registry.item)
    if !rest.isEmpty, let t = all.firstIndex(where: { $0.0 == "Tools" }) { all[t].1.insert(contentsOf: rest + [separator], at: 2) }
    // The page's own keys win: a key means one thing in the whole window.
    let taken = Dictionary(all.flatMap(\.1).filter { $0.act != nil && $0.mods.contains(.command) }.map { (keyName($0), $0.act!) },
                           uniquingKeysWith: { a, _ in a })
    return all.filter { !$0.1.isEmpty }.map { title, items in
        (title, items.map { i in
            guard let owner = taken[keyName(i)], owner != i.act else { return i }
            var free = i
            (free.key, free.mods) = ("", [])
            return free
        })
    }
}

/// The app's own items, for the page's Help to find beside its actions: {title, key}, the key as the page writes one.
func menuRows() -> [[String: String]] {
    let own = menus().flatMap(\.1).filter {
        $0.action != nil && $0.action != #selector(App.importFile(_:)) || ["Open Recent", "Save"].contains($0.title)
    }
    return own.map { i in
        let mods = [(NSEvent.ModifierFlags.control, "Ctrl"), (.option, "Alt"), (.shift, "Shift"), (.command, "Cmd")]
            .filter { i.mods.contains($0.0) }.map(\.1)
        return ["title": i.title, "key": i.key.isEmpty ? "" : (mods + [i.key.uppercased()]).joined(separator: " ")]
    }
}

/// The menu bar. The page's keys without Command or Control (F, Shift I, Delete) are shown beside their
/// items and left to the page, which knows when a letter is typed into a field.
final class MenuBar: NSMenu {
    override func performKeyEquivalent(with e: NSEvent) -> Bool {
        e.modifierFlags.isDisjoint(with: [.command, .control]) ? false : super.performKeyEquivalent(with: e)
    }
}

func keyName(_ i: Item) -> String {
    guard !i.key.isEmpty else { return "" }
    var parts: [String] = []
    if i.mods.contains(.control) { parts.append("ctrl") }
    if i.mods.contains(.option) { parts.append("opt") }
    if i.mods.contains(.shift) { parts.append("shift") }
    if i.mods.contains(.command) { parts.append("cmd") }
    return (parts + [i.key]).joined(separator: "+")
}

// MARK: - the application

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate, NSMenuItemValidation {
    var windows: [String: ProjectWindow] = [:]
    let recentMenu = NSMenu(title: "Open Recent")
    var signals: [DispatchSourceSignal] = []
    private var look: NSKeyValueObservation?
    private var start: StartWindow?
    private var panel: SettingsWindow?

    func buildMenu() -> NSMenu {
        let bar = MenuBar()
        for (title, items) in menus() {
            let top = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let m = NSMenu(title: title)
            for i in items {
                if i.title == "-" { m.addItem(.separator()); continue }
                // Shift on a letter is spelled as the capital letter, the way the keyboard reports it.
                let shifted = i.mods.contains(.shift) && i.key.first?.isLetter == true
                let mi = NSMenuItem(title: i.title, action: i.action ?? #selector(choose(_:)),
                                    keyEquivalent: shifted ? i.key.uppercased() : i.key)
                mi.keyEquivalentModifierMask = shifted ? i.mods.subtracting(.shift) : i.mods
                if i.action == nil { mi.representedObject = Choice(i) }
                if i.action == nil || i.action.map({ responds(to: $0) }) == true {
                    mi.target = self  // App's own actions; the rest go down the responder chain
                }
                (mi.isHidden, mi.allowsKeyEquivalentWhenHidden) = (i.hidden, i.hidden)
                if i.title == "Open Recent" {
                    mi.action = nil
                    recentMenu.delegate = self
                    if let old = recentMenu.supermenu { old.items.first { $0.submenu === recentMenu }?.submenu = nil }
                    mi.submenu = recentMenu
                }
                if i.title == "Services" {
                    mi.action = nil
                    mi.submenu = NSMenu(title: "Services")
                    NSApp.servicesMenu = mi.submenu
                }
                m.addItem(mi)
            }
            top.submenu = m
            bar.addItem(top)
            if title == "Window" { NSApp.windowsMenu = m }
            if title == "Help" { NSApp.helpMenu = m }  // the system puts its search of every item here
        }
        return bar
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        NSApp.mainMenu = buildMenu()
        Pointers.shared.onChange = { [weak self] in self?.windows.values.forEach { $0.tellPage() } }
        Pointers.shared.start()
        NSApp.appearance = Settings.appearance
        Settings.onChange = { [weak self] in
            NSApp.appearance = Settings.appearance
            self?.windows.values.forEach { $0.tellPage() }
            if self?.start?.window.isVisible == true { self?.start?.paint() }
        }
        look = NSApp.observe(\.effectiveAppearance) { [weak self] _, _ in  // the system's, when Settings follow it
            DispatchQueue.main.async { self?.windows.values.forEach { $0.matchTitleBar() } }
        }
        NSApp.applicationIconImage = drawIcon(512)
        for s in [SIGTERM, SIGINT, SIGHUP] {  // a signal quits cleanly, stopping started daemons
            signal(s, SIG_IGN)
            // Handled off the main queue: an app with no window may be napping, and a signal must
            // still stop the daemons and exit at once.
            let src = DispatchSource.makeSignalSource(signal: s, queue: .global(qos: .userInitiated))
            src.setEventHandler { Daemon.stopAll(); exit(0) }
            src.resume()
            signals.append(src)
        }
        if let path = env["ANYSHAPE_MACOS_SHOT"], !path.isEmpty {  // SIGUSR1: snapshot the front window again
            signal(SIGUSR1, SIG_IGN)
            let src = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
            src.setEventHandler { [weak self] in
                if let p = self?.panel?.window, p.isVisible { picture(of: p, to: URL(fileURLWithPath: path)) }
                else if let w = self?.current { w.shot(to: URL(fileURLWithPath: path)) } else { self?.start?.shot(to: URL(fileURLWithPath: path)) }
            }
            src.resume()
            signals.append(src)
        }
        var args = Array(CommandLine.arguments.dropFirst())
        var paths: [String] = []
        while let a = args.first {
            args.removeFirst()
            if a == "--url" { if !args.isEmpty { args.removeFirst() }; continue }
            if a.hasPrefix("--") { continue }  // our other flags take no value
            if a.hasPrefix("-") { if !args.isEmpty { args.removeFirst() }; continue }  // NSUserDefaults pair
            paths.append(a)
        }
        for p in paths { open(URL(fileURLWithPath: p), sheet: launchSheet) }
        if let u = launchURL { openPage(u) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            guard self.windows.isEmpty, self.opening == 0, launchURL == nil, !self.addressed else { return }
            // Launched with nothing to open: the projects open at the last quit, else the start window.
            let last = (defaults.stringArray(forKey: App.openKey) ?? [])
                .filter { FileManager.default.fileExists(atPath: $0 + "/anyshape.json") }
            if last.isEmpty { self.showStart(nil) } else { last.forEach { self.open(URL(fileURLWithPath: $0)) } }
        }
    }

    /// Folders and files from the Finder or `open -a`; a daemon's address (`open -a APP URL`) attaches,
    /// in this instance, without reading the folder.
    func application(_ app: NSApplication, open urls: [URL]) {
        for u in urls { if u.isFileURL { open(u) } else { addressed = true; openPage(u) } }
    }

    private var addressed = false  // an address arrived as an open event: this launch reopens nothing

    private var opening = 0  // addresses still being asked for their project

    /// A window on the daemon at `u`, started by someone else: ask it its project (no disk), then load it.
    func openPage(_ u: URL) {
        let q = URLComponents(url: u, resolvingAgainstBaseURL: false)?.queryItems ?? []
        guard u.scheme == "http", ["127.0.0.1", "localhost"].contains(u.host ?? ""), let port = u.port,
              let token = q.first(where: { $0.name == "token" })?.value else {
            alert("Not the address of an Any Shape project: \(u.scheme ?? "")://\(u.host ?? "")")
            return
        }
        let e = Daemon.Endpoint(port: port, token: token, pid: 0)
        opening += 1
        DispatchQueue.global(qos: .userInitiated).async {
            let r = Daemon.request(e, "/api/ping", timeout: 5)
            let j = r.flatMap { $0.status == 200 ? try? JSONSerialization.jsonObject(with: $0.data) as? [String: Any] : nil }
            DispatchQueue.main.async {
                self.opening -= 1
                guard let project = j?["project"] as? String else {
                    self.alert("Nothing answers at 127.0.0.1:\(port), or the token is not its.")
                    return
                }
                let dir = URL(fileURLWithPath: project)
                let sheet = q.contains { $0.name == "sheet" }
                let e = Daemon.Endpoint(port: port, token: token, pid: (j?["pid"] as? NSNumber)?.int32Value ?? 0)
                self.noteRecent(dir, system: false)
                if let w = self.windows[windowKey(dir)] {
                    w.window.makeKeyAndOrderFront(nil)
                    if sheet { w.sheet = true }
                    if w.endpoint?.port != port || w.endpoint?.token != token { w.attach(u, e) } else if sheet { w.reload() }
                    return
                }
                self.register(ProjectWindow(dir: dir, sheet: sheet, page: u, endpoint: e))
            }
        }
    }

    /// A modal message, also recorded so an agent sees it.
    func alert(_ msg: String) {
        record("alert", ["msg": msg])
        let a = NSAlert()
        a.messageText = msg
        a.runModal()
    }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if !hasVisibleWindows && windows.isEmpty { showStart(nil) }
        return true
    }

    /// A copy started for one address (`open -n ... --url`) quits with its window: each `anyshape open`
    /// would otherwise leave a copy behind.
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { launchURL != nil }

    func applicationWillTerminate(_ n: Notification) {
        let folders = windows.values.map(\.dir.path)
        // An attached launch keeps the list of the last real quit.
        if remember && launchURL == nil && !(addressed && folders.isEmpty) {
            defaults.set(folders, forKey: App.openKey)
            defaults.synchronize()  // the process exits right after this
        }
        Daemon.stopAll()
    }

    static let openKey = "AnyShapeOpen"

    func open(_ url: URL) { open(url, sheet: false) }

    func open(_ url: URL, sheet: Bool) {
        guard let dir = projectDir(url) else {
            let fm = FileManager.default
            let d = fm.fileExists(atPath: url.path) && !url.hasDirectoryPath ? url.deletingLastPathComponent() : url
            alert(!fm.fileExists(atPath: url.path) ? "\(url.path) does not exist."
                : access(d.path, R_OK | X_OK) != 0
                ? "Any Shape cannot read \(d.path). Allow it in System Settings, Privacy & Security, Files and Folders."
                : "No anyshape.json in \(url.path) or above it.")
            return
        }
        noteRecent(dir)
        let sheet = sheet || isSheet(url, of: dir)
        if let w = windows[windowKey(dir)] {
            w.window.makeKeyAndOrderFront(nil)
            if sheet {  // reload with the sheet open, even if the person closed it since
                w.sheet = true
                w.reload()
            }
            return
        }
        register(ProjectWindow(dir: dir, sheet: sheet))
    }

    func register(_ w: ProjectWindow) {
        w.onClose = { [weak self] w in  // after the close returns: a window must outlive its own close
            DispatchQueue.main.async {
                guard let self else { return }
                self.windows.removeValue(forKey: windowKey(w.dir))
                if self.windows.isEmpty, launchURL == nil, !self.moving { self.showStart(nil) }
            }
        }
        windows[windowKey(w.dir)] = w
        start?.window.orderOut(nil)
        if let h = host, h.isVisible {
            h.addTabbedWindow(w.window, ordered: .above)
            w.window.makeKeyAndOrderFront(nil)
            record("tab", ["project": w.dir.path, "of": h.tabbedWindows?.count ?? 1])
        }
        host = nil
    }

    /// The project window menu verbs act on: the main window, or the frontmost project window
    /// while the app is in the background.
    var current: ProjectWindow? {
        (NSApp.mainWindow?.delegate as? ProjectWindow)
            ?? NSApp.orderedWindows.lazy.compactMap { $0.delegate as? ProjectWindow }.first
    }

    @objc func openDocument(_ sender: Any?) {
        let p = NSOpenPanel()
        p.canChooseDirectories = true
        p.canChooseFiles = true
        p.allowsMultipleSelection = true
        p.prompt = "Open"
        if p.runModal() == .OK { p.urls.forEach(open) }
    }

    @objc func showStart(_ sender: Any?) {
        host = nil
        if start == nil { start = StartWindow(app: self) }
        start?.show()
    }

    /// The + of a window's tab bar.
    @objc func newWindowForTab(_ sender: Any?) {
        showStart(sender)
        host = NSApp.windows.first { $0.delegate is ProjectWindow && $0 === (sender as? NSWindow ?? NSApp.mainWindow) } ?? current?.window
    }
    private weak var host: NSWindow?  // the next project opened is a tab of this one

    @objc func settings(_ sender: Any?) {
        if panel == nil { panel = SettingsWindow() }
        panel?.window.makeKeyAndOrderFront(nil)
    }

    @objc func newProject(_ sender: Any?) { newProject(from: "scene") }

    /// Where it goes and what it starts from, in one panel; then its window.
    func newProject(from template: String) {
        Templates.load {
            let p = NSSavePanel()
            p.nameFieldStringValue = "untitled"
            p.nameFieldLabel = "Name:"
            p.canCreateDirectories = true
            p.directoryURL = Settings.folder
            p.prompt = "Create"
            let from = NSPopUpButton()
            for t in Templates.all {
                from.addItem(withTitle: t.name == "scene" ? "Empty" : "\(Registry.titled(t.name)): \(t.about)")
                from.lastItem?.representedObject = t.name
                if t.name == template { from.select(from.lastItem) }
            }
            let row = NSStackView(views: [NSTextField(labelWithString: "Start from:"), from])
            row.edgeInsets = NSEdgeInsets(top: 10, left: 20, bottom: 10, right: 20)
            if !Templates.all.isEmpty { p.accessoryView = row }
            guard p.runModal() == .OK, let url = p.url else { return }
            let name = from.selectedItem?.representedObject as? String ?? "scene"
            DispatchQueue.global(qos: .userInitiated).async {
                let r = Result { try createProject(url, from: name) }
                DispatchQueue.main.async {
                    switch r {
                    case .success(let u): self.open(u)
                    case .failure(let e): self.alert(e.localizedDescription)
                    }
                }
            }
        }
    }

    // MARK: the project as a folder

    /// A project is a folder: the copy has all of it but what the app keeps for itself, under its own name.
    @objc func saveCopy(_ sender: Any?) {
        guard let w = current else { return }
        let p = NSSavePanel()
        p.nameFieldStringValue = w.dir.lastPathComponent + " copy"
        p.directoryURL = w.dir.deletingLastPathComponent()
        p.canCreateDirectories = true
        p.beginSheetModal(for: w.window) { if $0 == .OK, let to = p.url { self.copy(w, to: to) } }
    }

    func copy(_ w: ProjectWindow, to: URL) {
        let from = w.dir
        DispatchQueue.global(qos: .userInitiated).async {
            let r = Result { try copyProject(from, to: to) }
            DispatchQueue.main.async {
                if case .failure(let e) = r { self.alert(e.localizedDescription); return }
                w.say("Saved a copy: \((to.path as NSString).abbreviatingWithTildeInPath)")
            }
        }
    }

    @objc func rename(_ sender: Any?) {
        guard let w = current else { return }
        let a = NSAlert()
        a.messageText = "Rename the project"
        a.informativeText = "Its folder takes the same name."
        a.addButton(withTitle: "Rename")
        a.addButton(withTitle: "Cancel")
        let name = NSTextField(string: w.dir.lastPathComponent)
        name.frame = NSRect(x: 0, y: 0, width: 260, height: 24)
        a.accessoryView = name
        a.window.initialFirstResponder = name
        a.beginSheetModal(for: w.window) { if $0 == .alertFirstButtonReturn { self.rename(w, to: name.stringValue) } }
    }

    private var moving = false  // a project between its old folder and its new one: the last window is not closing

    /// The process of the project stops, the folder moves, and the window opens on it again where it was.
    func rename(_ w: ProjectWindow, to typed: String) {
        let name = typed.trimmingCharacters(in: .whitespacesAndNewlines), from = w.dir
        let to = from.deletingLastPathComponent().appendingPathComponent(name)
        if name == from.lastPathComponent { return }
        if name.isEmpty || name.hasPrefix(".") || name.contains("/") || name.contains(":") {
            alert("A project's name cannot be empty, start with a dot, or hold / or a colon.")
            return
        }
        if FileManager.default.fileExists(atPath: to.path), name.lowercased() != from.lastPathComponent.lowercased() {
            alert("\(to.path) already exists.")
            return
        }
        let e = w.endpoint, frame = w.window.frame
        moving = true
        DispatchQueue.global(qos: .userInitiated).async {
            let r = Result {
                if let e, Daemon.busy(e, for: 1) { throw Failure(msg: "A command is running in this project. Rename it when it is done.") }
                DispatchQueue.main.sync { w.window.close() }
                w.daemon.stop()
                if let e, e.pid > 0, kill(e.pid, 0) == 0 {
                    _ = anyshape(["-C", from.path, "stop"])
                    for _ in 0..<500 where kill(e.pid, 0) == 0 { usleep(20_000) }
                }
                try FileManager.default.moveItem(at: from, to: to)
                _ = anyshape(["-C", to.path, "project", "name=\(name)"])
            }
            DispatchQueue.main.async {
                self.moving = false
                var now = to
                if case .failure(let err) = r { self.alert(err.localizedDescription); now = from }
                else { self.forget(from) ; record("renamed", ["project": to.path]) }
                self.open(now)
                self.windows[windowKey(now)]?.window.setFrame(frame, display: true)
            }
        }
    }

    /// The materials sheet, written as it is now, on the system's print panel; a drawing or a report in
    /// a window of its own prints that.
    @objc func printReport(_ sender: Any?) {
        if let k = NSApp.keyWindow, !(k.delegate is ProjectWindow), let v = k.contentView as? WKWebView {
            v.printOperation(with: .shared).runModal(for: k, delegate: nil, didRun: nil, contextInfo: nil)
            return
        }
        guard let w = current, let e = w.endpoint else { return }
        w.say("Writing the report to print it")
        DispatchQueue.global(qos: .userInitiated).async {
            _ = Daemon.request(e, "/api/cmd", body: ["argv": ["report"], "json": false], timeout: 3600)
            let pdf = Daemon.request(e, "/api/file/report.pdf", timeout: 60).flatMap { $0.status == 200 ? PDFDocument(data: $0.data) : nil }
            DispatchQueue.main.async {
                record("print", ["pages": pdf?.pageCount ?? 0])
                guard let pdf, let op = pdf.printOperation(for: .shared, scalingMode: .pageScaleToFit, autoRotate: true) else {
                    w.say("The report could not be written. Findings says what is wrong.", "error")
                    return
                }
                op.jobTitle = w.window.title
                if env["ANYSHAPE_MACOS_DRY"] != "1" { op.runModal(for: w.window, delegate: nil, didRun: nil, contextInfo: nil) }
            }
        }
    }

    /// The project window with the keyboard; nil while Settings, a panel or a drawing has it.
    private var typing: ProjectWindow? {
        guard let k = NSApp.keyWindow else { return current }  // the app is in the background
        return (k.delegate as? ProjectWindow) ?? (k.sheetParent?.delegate as? ProjectWindow)
    }

    @objc func choose(_ sender: NSMenuItem) {
        guard let i = (sender.representedObject as? Choice)?.item else { return }
        if let argv = i.verb { current?.run(argv); return }
        if let js = i.js { current?.script(js); return }
        guard let w = typing, NSApp.keyWindow?.sheetParent == nil else {
            if let t = i.text { NSApp.sendAction(t, to: nil, from: sender) }
            return
        }
        guard let t = i.text else { w.act(i.act ?? ""); return }
        w.editingText { text in
            guard text else { w.act(i.act ?? ""); return }
            if ["undo", "redo"].contains(i.act) { w.web.evaluateJavaScript("document.execCommand('\(i.act!)')"); return }
            NSApp.sendAction(t, to: w.web, from: sender)
        }
    }

    /// A row of the page's Help that is the app's own item. Open Recent is a submenu: the start window shows the same.
    func chooseItem(_ title: String) {
        if title == "Open Recent" { showStart(nil); return }
        for m in NSApp.mainMenu?.items.compactMap(\.submenu) ?? [] {
            let i = m.indexOfItem(withTitle: title)
            if i >= 0 { m.performActionForItem(at: i); return }
        }
    }

    /// The page listed its actions: the menus follow, and the next launch starts from them.
    func list(_ rows: [[String: String]]) {
        guard rows != Registry.rows else { return }
        Registry.rows = rows
        defaults.set(rows, forKey: Registry.key)
        NSApp.mainMenu = buildMenu()
    }

    @objc func reload(_ sender: Any?) { current?.reload() }

    /// STEP and STL files as parts, by the verb an agent types.
    @objc func importFile(_ sender: Any?) {
        guard let w = current else { return }
        let p = NSOpenPanel()
        p.allowsMultipleSelection = true
        p.allowedContentTypes = ["step", "stp", "stl"].compactMap { UTType(filenameExtension: $0) }
        p.prompt = "Import"
        p.beginSheetModal(for: w.window) { if $0 == .OK { p.urls.forEach { w.run(["import", $0.path]) } } }
    }

    @objc func showInFinder(_ sender: Any?) {
        if let w = current { NSWorkspace.shared.activateFileViewerSelecting([w.dir]) }
    }

    @objc func installCLI(_ sender: Any?) {
        let dir = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/bin")
        let a = NSAlert()
        do {
            let path = try installLauncher(into: dir)
            a.messageText = "Installed \(path.path)"
            if !(env["PATH"] ?? "").split(separator: ":").contains(Substring(dir.path)) {
                a.informativeText = "Add \(dir.path) to PATH."
            }
        } catch {
            a.messageText = error.localizedDescription
        }
        a.runModal()
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if let i = (item.representedObject as? Choice)?.item {
            if i.text != nil, let t = i.text, typing == nil { return NSApp.target(forAction: t, to: nil, from: item) != nil }
            guard let w = current, w.endpoint != nil else { return false }
            guard let id = i.act else { return true }
            item.state = w.marked.contains(id) ? .on : .off
            // A standard item may be a text field's, or wait on what was copied: the page decides when it is chosen.
            return i.text != nil ? id != "cut" || w.applies.contains("cut") || !Registry.rows.contains { $0["id"] == "cut" } : w.applies.contains(id)
        }
        if [#selector(reload(_:)), #selector(showInFinder(_:)), #selector(importFile(_:)), #selector(saveCopy(_:)),
            #selector(rename(_:)), #selector(printReport(_:))].contains(item.action) {
            return current != nil
        }
        return true
    }

    // MARK: recent projects

    static let recentKey = "AnyShapeRecent"

    /// `system`: also the system's recent documents, which reads the folder.
    func noteRecent(_ dir: URL, system: Bool = true) {
        guard remember else { return }
        var list = defaults.stringArray(forKey: App.recentKey) ?? []
        list.removeAll { $0 == dir.path }
        list.insert(dir.path, at: 0)
        defaults.set(Array(list.prefix(12)), forKey: App.recentKey)
        Covers.keep(Array(list.prefix(12)))
        if system && isolated == nil { NSDocumentController.shared.noteNewRecentDocumentURL(dir) }
    }

    /// The recent projects that are still there, the last one used first.
    var recents: [String] {
        (defaults.stringArray(forKey: App.recentKey) ?? [])
            .filter { FileManager.default.fileExists(atPath: $0 + "/anyshape.json") }
    }

    func forget(_ dir: URL) {
        defaults.set((defaults.stringArray(forKey: App.recentKey) ?? []).filter { $0 != dir.path }, forKey: App.recentKey)
    }

    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        let m = NSMenu()
        addRecents(to: m)
        if m.numberOfItems > 0 { m.addItem(.separator()) }
        for (t, a) in [("New Project...", #selector(newProject(_:))), ("Open...", #selector(openDocument(_:)))] {
            m.addItem(withTitle: t, action: a, keyEquivalent: "").target = self
        }
        return m
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        guard menu === recentMenu else { return }
        menu.removeAllItems()
        addRecents(to: menu)
        if menu.numberOfItems > 0 { menu.addItem(.separator()) }
        let clear = NSMenuItem(title: "Clear Menu", action: #selector(clearRecent(_:)), keyEquivalent: "")
        clear.target = self
        menu.addItem(clear)
    }

    private func addRecents(to menu: NSMenu) {
        for p in recents {
            let mi = NSMenuItem(title: (p as NSString).lastPathComponent, action: #selector(openRecent(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = p as NSString
            mi.toolTip = p
            mi.image = NSWorkspace.shared.icon(forFile: p)
            mi.image?.size = NSSize(width: 16, height: 16)
            menu.addItem(mi)
        }
    }

    @objc func openRecent(_ sender: NSMenuItem) {
        if let p = sender.representedObject as? NSString { open(URL(fileURLWithPath: p as String)) }
    }

    @objc func clearRecent(_ sender: Any?) {
        defaults.removeObject(forKey: App.recentKey)
        Covers.keep([])
        if isolated == nil { NSDocumentController.shared.clearRecentDocuments(nil) }
        if start?.window.isVisible == true { start?.paint() }
    }
}

// MARK: - the command line: new projects and the launcher

/// Run this repository's `anyshape` command in-process (no daemon) and wait for it.
func anyshape(_ args: [String]) -> (code: Int32, out: String, err: String) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: python)
    p.arguments = ["-m", "anyshape"] + args
    var e = env
    e["ANYSHAPE_NO_DAEMON"] = "1"
    if !repoRoot.isEmpty { e["PYTHONPATH"] = repoRoot + (e["PYTHONPATH"].map { ":" + $0 } ?? "") }
    p.environment = e
    p.standardInput = FileHandle.nullDevice
    let err = Pipe(), out = Pipe()
    p.standardError = err
    p.standardOutput = out
    do { try p.run() } catch { return (-1, "", "Could not start \(python): \(error.localizedDescription)") }
    var said = Data()
    let read = DispatchGroup()
    DispatchQueue.global().async(group: read) { said = out.fileHandleForReading.readDataToEndOfFile() }
    let data = err.fileHandleForReading.readDataToEndOfFile()
    read.wait()
    p.waitUntilExit()
    return (p.terminationStatus, String(decoding: said, as: UTF8.self), String(decoding: data, as: UTF8.self))
}

/// Everything in the project's folder but `.anyshape` (its process, history and caches) and compiled Python,
/// in a new folder, with that folder's name.
func copyProject(_ from: URL, to: URL) throws {
    let fm = FileManager.default
    guard !fm.fileExists(atPath: to.path) else { throw Failure(msg: "\(to.path) already exists.") }
    guard !(windowKey(to) + "/").hasPrefix(windowKey(from) + "/") else { throw Failure(msg: "A copy cannot go inside its own project.") }
    try fm.createDirectory(at: to, withIntermediateDirectories: true)
    for f in try fm.contentsOfDirectory(atPath: from.path) where ![".anyshape", "__pycache__"].contains(f) {
        try fm.copyItem(at: from.appendingPathComponent(f), to: to.appendingPathComponent(f))
    }
    let r = anyshape(["-C", to.path, "project", "name=\(to.lastPathComponent)"])
    guard r.code == 0 else { throw Failure(msg: r.err.isEmpty ? "The copy could not be named (\(r.code))." : r.err) }
    record("copied", ["project": to.path])
}

/// `anyshape -C PARENT new NAME --from TEMPLATE`: the same verb an agent uses. Returns the new project folder.
func createProject(_ url: URL, from template: String = "scene") throws -> URL {
    let r = anyshape(["-C", url.deletingLastPathComponent().path, "new", url.lastPathComponent, "--from", template])
    guard r.code == 0 else { throw Failure(msg: r.err.isEmpty ? "anyshape new failed (\(r.code))." : r.err) }
    return url
}

/// Write `anyshape` into `dir`: a shell script that runs the app's own command line, or this repository's
/// with its Python. Refuses to replace a file it did not write.
func installLauncher(into dir: URL) throws -> URL {
    guard carried != nil || !repoRoot.isEmpty else { throw Failure(msg: "This build does not know its repository.") }
    let path = dir.appendingPathComponent("anyshape")
    let mark = "# written by Any Shape.app"
    if let old = try? String(contentsOf: path, encoding: .utf8), !old.contains(mark) {
        throw Failure(msg: "\(path.path) exists and was not written by Any Shape.")
    }
    let q = { (s: String) in "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }
    let script = carried.map { "#!/bin/sh\n\(mark)\nexec \(q($0)) \"$@\"\n" } ?? """
        #!/bin/sh
        \(mark)
        exec env PYTHONPATH=\(q(repoRoot))"${PYTHONPATH:+:$PYTHONPATH}" \(q(python)) \
        -c 'import sys; from anyshape.cli import main; sys.exit(main())' "$@"

        """
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    try script.write(to: path, atomically: true, encoding: .utf8)
    try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: path.path)
    return path
}

/// The icon, drawn in code: an isometric block on the Dark Dimmed canvas, one face lit in the
/// accent blue, its edges traced like the window's edge overlay.
func drawIcon(_ size: CGFloat) -> NSImage {
    NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in
        let s = size / 1024
        let body = NSRect(x: 100 * s, y: 100 * s, width: 824 * s, height: 824 * s)
        let tile = NSBezierPath(roundedRect: body, xRadius: 185 * s, yRadius: 185 * s)
        NSGraphicsContext.current?.saveGraphicsState()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor.black.withAlphaComponent(0.35)
        shadow.shadowOffset = NSSize(width: 0, height: -10 * s)
        shadow.shadowBlurRadius = 24 * s
        shadow.set()
        NSGradient(starting: NSColor(srgbRed: 0.18, green: 0.20, blue: 0.23, alpha: 1), ending: dimmed)!
            .draw(in: tile, angle: -90)
        NSGraphicsContext.current?.restoreGraphicsState()
        NSColor(srgbRed: 0.27, green: 0.30, blue: 0.34, alpha: 1).setStroke()
        tile.lineWidth = 4 * s
        tile.stroke()

        let c = NSPoint(x: 512 * s, y: 500 * s), r = 250 * s
        let dx = r * cos(.pi / 6), dy = r * sin(.pi / 6)
        let top = NSPoint(x: c.x, y: c.y + r), left = NSPoint(x: c.x - dx, y: c.y + dy)
        let right = NSPoint(x: c.x + dx, y: c.y + dy), bottom = NSPoint(x: c.x, y: c.y - r)
        let bl = NSPoint(x: c.x - dx, y: c.y - dy), br = NSPoint(x: c.x + dx, y: c.y - dy)
        func face(_ pts: [NSPoint], _ color: NSColor) {
            let p = NSBezierPath()
            p.move(to: pts[0]); pts.dropFirst().forEach { p.line(to: $0) }; p.close()
            color.setFill(); p.fill()
            NSColor(srgbRed: 0.68, green: 0.73, blue: 0.78, alpha: 1).setStroke()
            p.lineWidth = 14 * s; p.lineJoinStyle = .round; p.stroke()
        }
        face([top, right, c, left], NSColor(srgbRed: 0x53 / 255.0, green: 0x9B / 255.0, blue: 0xF5 / 255.0, alpha: 1))
        face([left, c, bottom, bl], NSColor(srgbRed: 0x2D / 255.0, green: 0x33 / 255.0, blue: 0x3B / 255.0, alpha: 1))
        face([c, right, br, bottom], NSColor(srgbRed: 0x37 / 255.0, green: 0x3E / 255.0, blue: 0x47 / 255.0, alpha: 1))
        return true
    }
}

/// Write the PNGs `iconutil` turns into `AnyShape.icns`.
func writeIconset(_ dir: URL) throws {
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    for base in [16, 32, 128, 256, 512] {
        for scale in [1, 2] {
            let px = base * scale
            let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                       samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                       colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
            drawIcon(CGFloat(px)).draw(in: NSRect(x: 0, y: 0, width: px, height: px))
            NSGraphicsContext.restoreGraphicsState()
            let name = scale == 1 ? "icon_\(base)x\(base).png" : "icon_\(base)x\(base)@2x.png"
            try rep.representation(using: .png, properties: [:])!.write(to: dir.appendingPathComponent(name))
        }
    }
}

// MARK: - main

let argv = CommandLine.arguments
func flag(_ name: String) -> String? {
    guard let i = argv.firstIndex(of: name) else { return nil }
    return i + 1 < argv.count ? argv[i + 1] : ""
}

let app = NSApplication.shared
if flag("--menu") != nil {
    for (title, items) in menus() {
        for i in items where i.title != "-" {
            record("menu", ["menu": title, "item": i.title, "key": keyName(i),
                            "verb": i.verb?.joined(separator: " ") ?? "", "act": i.act ?? ""])
        }
    }
    exit(0)
}
if let d = flag("--iconset") {
    do { try writeIconset(URL(fileURLWithPath: d)); exit(0) } catch { fputs("\(error)\n", stderr); exit(1) }
}
if let d = flag("--new") {
    do { record("created", ["project": try createProject(URL(fileURLWithPath: d)).path]); exit(0) } catch {
        fputs("\(error.localizedDescription)\n", stderr)
        exit(1)
    }
}
if let d = flag("--install-cli") {
    do { record("installed", ["path": try installLauncher(into: URL(fileURLWithPath: d)).path]); exit(0) } catch {
        fputs("\(error.localizedDescription)\n", stderr)
        exit(1)
    }
}
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
