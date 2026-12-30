import AppKit
import DeskTileCore

/// Wires the tile together: the window and its saved place, the data-home
/// lookup and watcher, the throttle and glance, and the window child. Glance
/// runs at launch, on wake and after a change to `postoffice.db` or
/// `postoffice.db-wal`; never on a schedule. The data home comes from
/// `postoffice home`, asked at launch and on wake until it answers. An open
/// request (`--open-window` or SIGUSR1) opens what a click would, once the
/// window has something to open. The tile keeps its top-left corner (the
/// anchor) when glance's answer changes its size, moved up or left only as
/// far as it must to stay on screen; only a drag moves the anchor and saves it.
@MainActor
final class TileController: NSObject, NSApplicationDelegate {
    /// Long enough for the child's SIGTERM, then its SIGKILL 5 seconds later.
    static let quitWait: Double = 6

    private let paths = TilePaths(environment: ProcessInfo.processInfo.environment)
    private let defaults = UserDefaults(suiteName: TilePosition.suiteName) ?? .standard
    private let view = TileView()
    private var window: TileWindow?
    private var throttle: RefreshThrottle?
    private var watcher: Watcher?
    private var watchedHome: String?
    private var watcherState = WatcherState()
    /// The data home `postoffice home` gave, kept for the life of the process.
    private var dataHome: String?
    private var lookingUpHome = false
    private var lastOutcome: GlanceOutcome?
    private var supervisor: WindowSupervisor?
    private var openRequest = OpenRequest()
    /// The top-left corner the owner chose: restored at launch, moved by a drag.
    private var anchor = CGPoint.zero

    func start() {
        let screens = NSScreen.screens
        let main = (screens.first ?? NSScreen.main)?.visibleFrame ?? .zero
        let size = view.layout.size
        anchor = TilePosition.restore(
            from: defaults, size: size, visibleFrames: screens.map(\.visibleFrame),
            mainVisibleFrame: main)
        let window = TileWindow(frame: tileFrame(size: size))
        view.wantsLayer = true
        view.layer?.cornerRadius = TileView.cornerRadius
        view.layer?.masksToBounds = true
        window.contentView = view
        window.orderFrontRegardless()
        self.window = window

        let binary = paths.glanceBinary
        throttle = RefreshThrottle(
            scheduler: MainQueueScheduler(),
            run: { done in GlanceRunner.runInBackground(binary: binary, completion: done) },
            onOutcome: { [weak self] outcome in self?.show(outcome) })

        let supervisor = WindowSupervisor(
            launcher: ProcessWindowLauncher(binary: binary), scheduler: MainQueueScheduler(),
            onChange: { [weak self] state in
                guard let self else { return }
                self.view.footer = state.footer
                self.open(self.openRequest.stateChanged(to: state))
            })
        self.supervisor = supervisor
        view.onClick = { [weak self] in
            self?.open(self?.supervisor?.state.clickTarget)
        }
        view.onQuit = { NSApplication.shared.terminate(nil) }
        view.onDragged = { [weak self] in self?.dragged() }
        supervisor.start()

        lookUpHome()
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(didWake),
            name: NSWorkspace.didWakeNotification, object: nil)
        throttle?.refreshNow()
    }

    /// Opens the window in the browser as soon as it is serving (or held
    /// elsewhere), once. Called before `start` it waits for the first child.
    func requestOpenWindow() {
        open(openRequest.request(state: supervisor?.state ?? .starting))
    }

    private func open(_ target: URL?) {
        guard let target else { return }
        NSWorkspace.shared.open(target)
    }

    /// Asks `postoffice home` off the main thread, one lookup at a time. A
    /// path is kept and watched; a failed lookup records a failed watcher
    /// start, so the tile shows `Can't read the post office` at once, and is
    /// tried again on wake. Either way the latest glance outcome is shown
    /// again under the new watcher state.
    private func lookUpHome() {
        guard !lookingUpHome else { return }
        lookingUpHome = true
        HomeLookup.runInBackground(binary: paths.glanceBinary) { [weak self] home in
            guard let self else { return }
            self.lookingUpHome = false
            if let home {
                self.dataHome = home
                self.startWatching()
            } else {
                self.watcherState.record(.failed)
            }
            if let outcome = self.lastOutcome { self.show(outcome) }
        }
    }

    /// Watches the data home when it exists; a missing one is not a failure
    /// (glance then says there is no post office) and is tried again on wake.
    /// Every call records its result, so only the latest attempt can fail.
    private func startWatching() {
        guard let dataHome else { return }
        guard watcher?.isRunning != true else {
            watcherState.record(.alreadyRunning)
            return
        }
        var isFolder: ObjCBool = false
        guard FileManager.default.fileExists(atPath: dataHome, isDirectory: &isFolder),
            isFolder.boolValue
        else {
            watcherState.record(.dataHomeMissing)
            return
        }
        // FSEvents reports real paths, so compare against the real data home.
        let home = realPath(dataHome)
        let watcher = Watcher { [weak self] path in
            guard let self, let home = self.watchedHome,
                isRelevantChange(path: path, dataHome: home)
            else { return }
            self.throttle?.relevantChange()
        }
        watchedHome = home
        let started = watcher.start(folder: home)
        watcherState.record(started ? .started : .failed)
        self.watcher = started ? watcher : nil
    }

    @objc private func didWake(_ note: Notification) {
        if dataHome == nil {
            lookUpHome()
        } else {
            startWatching()
        }
        throttle?.refreshNow()
    }

    private func show(_ outcome: GlanceOutcome) {
        lastOutcome = outcome
        let state = watcherState.display(outcome)
        let layout = TileLayout(
            fullRows: state.fullBoxRows.count, collapsedRows: state.collapsedBoxRows.count,
            widestLabel: TileView.widestLabel(state.boxRows))
        if layout != view.layout {
            view.layout = layout
            window?.setFrame(tileFrame(size: layout.size), display: true)
        }
        view.state = state
    }

    /// The tile's frame at `size`, anchored at its top-left corner and kept on
    /// screen. Writes nothing to the defaults suite.
    private func tileFrame(size: CGSize) -> CGRect {
        TilePosition.frame(
            topLeft: anchor, size: size, visibleFrames: NSScreen.screens.map(\.visibleFrame))
    }

    /// A drag by the owner ended: its top-left corner becomes the anchor and
    /// is saved. Nothing else writes the defaults suite.
    private func dragged() {
        guard let frame = window?.frame else { return }
        anchor = CGPoint(x: frame.minX, y: frame.maxY)
        TilePosition.save(topLeft: anchor, to: defaults)
    }

    /// Stops the window child and waits for it to be gone, at most about 6
    /// seconds; it is never restarted after this.
    func stopWindow() {
        supervisor?.stop()
        _ = supervisor?.waitUntilChildGone(timeout: Self.quitWait)
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopWindow()
    }
}

private func realPath(_ path: String) -> String {
    guard let resolved = realpath(path, nil) else { return path }
    defer { free(resolved) }
    return String(cString: resolved)
}
