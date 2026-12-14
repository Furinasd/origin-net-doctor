import Cocoa
import UserNotifications
import WebKit

struct ConnectionSnapshot: Decodable {
    enum Selection: String, Decodable {
        case primary, secondary
        var title: String { self == .primary ? "首选线路" : "备用线路" }
    }
    enum Status: String, Decodable {
        case healthy, degraded, offline, stale, manual, unavailable, unknown
    }
    let status: Status
    let selected: Selection?
    let source: String
    let updated_at: TimeInterval?
    let observer_active: Bool?

    var hasObserver: Bool { source == "observer" || observer_active == true }
    var label: (String, String) {
        let route = selected.map { " · " + $0.title } ?? ""
        switch status {
        case .healthy: return ("连接正常" + route, "checkmark.circle")
        case .degraded: return ("一条线路可用" + route, "exclamationmark.circle")
        case .offline: return ("两条线路均未通过检查", "xmark.circle")
        case .stale: return ("连接信息已过期", "clock")
        case .manual: return ("已固定线路" + route, "hand.raised")
        case .unavailable: return ("未接入自动切换", "minus.circle")
        case .unknown: return ("暂时无法确认连接", "questionmark.circle")
        }
    }
}

// Ignore brief flaps. A gap, manual selection or a separate notifier starts a new baseline.
struct ChangeTracker {
    private enum State: Equatable {
        case active(ConnectionSnapshot.Selection), offline
    }
    private var previous: State?
    private var candidate: State?

    mutating func update(_ snapshot: ConnectionSnapshot) -> String? {
        guard snapshot.source == "mihomo", !snapshot.hasObserver else { self = ChangeTracker(); return nil }
        let current: State
        switch snapshot.status {
        case .healthy, .degraded:
            guard let selection = snapshot.selected else { self = ChangeTracker(); return nil }
            current = .active(selection)
        case .offline: current = .offline
        default: self = ChangeTracker(); return nil
        }
        guard let previous, previous != current else {
            self.previous = current
            candidate = nil
            return nil
        }
        guard candidate == current else { candidate = current; return nil }
        self.previous = current
        candidate = nil
        switch current {
        case .offline: return "两条线路均未通过检查。打开 Origin 查看状态。"
        case .active(let selection):
            return previous == .offline ? "连接已恢复，正在使用\(selection.title)。" : "已自动切换到\(selection.title)。"
        }
    }
}

final class LocalRequests: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, UNUserNotificationCenterDelegate {
    var window: NSWindow!
    var web: WKWebView!
    let service = Process()
    let input = Pipe()
    let output = Pipe()
    var origin: URL?
    var quitting = false
    let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    let connectionItem = NSMenuItem()
    let updatedItem = NSMenuItem()
    let alertsItem = NSMenuItem()
    let monitoringNote = NSMenuItem()
    var tracker = ChangeTracker()
    var timer: Timer?
    var request: URLSessionDataTask?
    var hasObserver = false
    var requestingPermission = false
    var lastAlertFailed = false
    var alertPreference: Bool {
        get { UserDefaults.standard.bool(forKey: "connectionAlerts") }
        set { UserDefaults.standard.set(newValue, forKey: "connectionAlerts") }
    }
    let localSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForResource = 10
        config.urlCache = nil
        return URLSession(configuration: config, delegate: LocalRequests(), delegateQueue: .main)
    }()

    func applicationDidFinishLaunching(_ notification: Notification) {
        if CommandLine.arguments.contains("--verify-notification") {
            verifyNotification()
            return
        }
        let menu = NSMenu()
        let appMenu = NSMenu()
        let item = NSMenuItem()
        menu.addItem(item)
        item.submenu = appMenu
        appMenu.addItem(withTitle: "显示窗口", action: #selector(showWindow), keyEquivalent: "0").target = self
        appMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 Origin Net Doctor", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let editItem = NSMenuItem()
        menu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editItem.submenu = editMenu
        for (title, selector, key) in [("撤销", "undo:", "z"), ("剪切", "cut:", "x"), ("复制", "copy:", "c"), ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            editMenu.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
        }
        NSApp.mainMenu = menu
        configureStatusMenu()
        UNUserNotificationCenter.current().delegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 940, height: 740), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.title = "Origin Net Doctor"
        window.minSize = NSSize(width: 660, height: 560)
        window.center()
        web = WKWebView()
        web.navigationDelegate = self
        web.uiDelegate = self
        window.contentView = web
        web.loadHTMLString("<html lang='zh'><body style='display:grid;place-items:center;height:100vh;margin:0;font:15px -apple-system;color:#48505c'>正在读取连接状态…</body></html>", baseURL: nil)
        if !CommandLine.arguments.contains("--background") {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        let data = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Origin Net Doctor")
        service.executableURL = Bundle.main.resourceURL!.appendingPathComponent("service/ond-service")
        service.arguments = [data.path]
        service.standardInput = input
        service.standardOutput = output
        service.terminationHandler = { [weak self] process in
            DispatchQueue.main.async {
                guard let self, !self.quitting else { return }
                self.serviceFailed("本机服务已退出（状态 \(process.terminationStatus)）。请退出并重新打开 App。")
            }
        }
        do { try service.run() }
        catch { serviceFailed("无法启动本机服务：\(error.localizedDescription)"); return }
        DispatchQueue.global().async { [weak self] in
            guard let self else { return }
            let bytes = self.output.fileHandleForReading.availableData
            DispatchQueue.main.async {
                guard !self.quitting, self.service.isRunning else { return }
                guard let line = String(data: bytes, encoding: .utf8),
                      let url = URL(string: line.trimmingCharacters(in: .whitespacesAndNewlines)),
                      url.scheme == "http", url.host == "127.0.0.1", url.port != nil else {
                    self.serviceFailed("无法读取本机服务地址，请退出并重新打开 App。")
                    return
                }
                self.origin = url
                self.web.load(URLRequest(url: url))
                self.pollConnection()
                let timer = Timer(timeInterval: 15, target: self, selector: #selector(self.pollConnection), userInfo: nil, repeats: true)
                self.timer = timer
                RunLoop.main.add(timer, forMode: .common)
            }
        }
    }

    func configureStatusMenu() {
        let menu = NSMenu()
        menu.autoenablesItems = false
        for item in [connectionItem, updatedItem] {
            item.isEnabled = false
            menu.addItem(item)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "显示窗口", action: #selector(showWindow), keyEquivalent: "").target = self
        menu.addItem(withTitle: "连接主页", action: #selector(showHome), keyEquivalent: "").target = self
        menu.addItem(withTitle: "高级诊断…", action: #selector(showDiagnostics), keyEquivalent: "").target = self
        menu.addItem(.separator())
        alertsItem.target = self
        alertsItem.action = #selector(toggleAlerts)
        menu.addItem(alertsItem)
        monitoringNote.isEnabled = false
        monitoringNote.isHidden = true
        menu.addItem(monitoringNote)
        refreshAlertsItem()
        let note = menu.addItem(withTitle: "关闭窗口后，进行中的留证会继续", action: nil, keyEquivalent: "")
        note.isEnabled = false
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Origin Net Doctor", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q").target = NSApp
        statusItem.menu = menu
        display("正在读取连接状态…", symbol: "ellipsis.circle")
    }

    func display(_ title: String, symbol: String, updatedAt: TimeInterval? = nil) {
        connectionItem.title = title
        if let updatedAt {
            let date = Date(timeIntervalSince1970: updatedAt)
            let value = DateFormatter.localizedString(from: date, dateStyle: Calendar.current.isDateInToday(date) ? .none : .short, timeStyle: .medium)
            updatedItem.title = "上次更新  " + value
        } else {
            updatedItem.title = "暂无更新时间"
        }
        statusItem.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Origin · " + title)
        statusItem.button?.toolTip = "Origin · " + title
    }

    @objc func pollConnection() {
        guard let origin, request == nil else { return }
        let endpoint = origin.appendingPathComponent("api/connection")
        request = localSession.dataTask(with: endpoint) { [weak self] data, response, error in
            DispatchQueue.main.async {
                guard let self, self.origin != nil, !self.quitting else { return }
                self.request = nil
                guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200, let data,
                      let snapshot = try? JSONDecoder().decode(ConnectionSnapshot.self, from: data) else {
                    self.display("读取连接状态失败", symbol: "questionmark.circle")
                    self.tracker = ChangeTracker()
                    return
                }
                self.hasObserver = snapshot.hasObserver
                self.refreshAlertsItem()
                let (title, symbol) = snapshot.label
                self.display(title, symbol: symbol, updatedAt: snapshot.updated_at)
                if self.alertPreference, let message = self.tracker.update(snapshot) {
                    self.scheduleAlert(message)
                }
            }
        }
        request?.resume()
    }

    func refreshAlertsItem() {
        alertsItem.title = requestingPermission ? "正在请求通知权限…" : "本应用切换提醒"
        alertsItem.state = alertPreference && !hasObserver ? .on : .off
        alertsItem.isEnabled = !requestingPermission && !hasObserver
        monitoringNote.title = hasObserver ? "已检测到原有助手，本应用暂停提醒" : "提醒发送失败，请检查系统通知设置"
        monitoringNote.isHidden = !hasObserver && !lastAlertFailed
    }

    @objc func toggleAlerts() {
        tracker = ChangeTracker()
        lastAlertFailed = false
        if alertPreference {
            alertPreference = false
            refreshAlertsItem()
            return
        }
        requestingPermission = true
        refreshAlertsItem()
        NSApp.activate(ignoringOtherApps: true)
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { granted, error in
            DispatchQueue.main.async {
                self.requestingPermission = false
                self.alertPreference = granted && error == nil
                self.refreshAlertsItem()
                if !self.alertPreference {
                    self.showError("无法启用切换提醒。请在系统设置的「通知」中允许 Origin Net Doctor 发送通知。")
                }
            }
        }
    }

    // Diagnostic mode consumes only the same bounded status enums as the live
    // observer. It cannot be used to inject arbitrary notification text.
    func verifyNotification() {
        let center = UNUserNotificationCenter.current()
        let input = FileHandle.standardInput.availableData
        guard let samples = try? JSONDecoder().decode([ConnectionSnapshot].self, from: input),
              samples.count <= 12 else { exit(10) }
        var test = ChangeTracker()
        guard let message = samples.compactMap({ test.update($0) }).first else { exit(11) }
        center.requestAuthorization(options: [.alert, .sound]) { granted, error in
            guard granted, error == nil else { print("permission-denied"); exit(12) }
            let id = "canary-" + UUID().uuidString
            let notification = Self.alert(message, id: id, testing: true)
            center.add(notification) { error in
                guard error == nil else { print("not-scheduled"); exit(13) }
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                    center.getDeliveredNotifications { notices in
                        let delivered = notices.contains { $0.request.identifier == id && $0.request.content.body == message }
                        center.removeDeliveredNotifications(withIdentifiers: [id])
                        center.removePendingNotificationRequests(withIdentifiers: [id])
                        if delivered && CommandLine.arguments.contains("--enable-alerts") {
                            UserDefaults.standard.set(true, forKey: "connectionAlerts")
                        }
                        print(delivered ? "delivered-and-removed" : "no-delivery-receipt")
                        exit(delivered ? 0 : 14)
                    }
                }
            }
        }
    }

    nonisolated static func alert(_ message: String, id: String, testing: Bool) -> UNNotificationRequest {
        let content = UNMutableNotificationContent()
        content.title = testing ? "[Canary] Origin · 切换测试" : "Origin · 连接变化"
        content.body = message
        if !testing { content.sound = .default }
        return UNNotificationRequest(identifier: id, content: content, trigger: nil)
    }

    func scheduleAlert(_ message: String) {
        let notification = Self.alert(message, id: "connectionChange", testing: false)
        UNUserNotificationCenter.current().add(notification) { error in
            DispatchQueue.main.async {
                self.lastAlertFailed = error != nil && self.alertPreference
                self.refreshAlertsItem()
            }
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        DispatchQueue.main.async { self.showHome(); completionHandler() }
    }

    @objc func showWindow() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func showPage(_ anchor: String) {
        showWindow()
        if let origin, let url = URL(string: "#" + anchor, relativeTo: origin) {
            web.load(URLRequest(url: url.absoluteURL))
        }
    }

    @objc func showHome() { showPage("home") }
    @objc func showDiagnostics() { showPage("overview") }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    func serviceFailed(_ message: String) {
        origin = nil
        timer?.invalidate()
        request?.cancel()
        display("本机服务已停止", symbol: "xmark.circle")
        web.loadHTMLString("<html lang='zh'><body style='display:grid;place-items:center;height:100vh;margin:0;font:15px -apple-system;color:#48505c'>本机服务不可用，请退出并重新打开 App。</body></html>", baseURL: nil)
        if window.isVisible { showError(message) }
    }

    func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Origin Net Doctor"
        alert.informativeText = message
        alert.runModal()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        timer?.invalidate()
        localSession.invalidateAndCancel()
        try? input.fileHandleForWriting.close()
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "about" { decisionHandler(.allow); return }
        if let origin, url.scheme == origin.scheme && url.host == origin.host && url.port == origin.port {
            decisionHandler(navigationAction.shouldPerformDownload ? .download : .allow)
        } else {
            if ["https", "http"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
            decisionHandler(.cancel)
        }
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let attachment = (navigationResponse.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?.contains("attachment") == true
        decisionHandler(attachment ? .download : .allow)
    }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.url : nil) }
    }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) { showError("报告未保存：\(error.localizedDescription)") }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
