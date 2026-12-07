import AppKit
import DeskTileCore

/// Wires the tile together: the window and its saved place, the data-home
/// watcher, the throttle and glance. Glance runs at launch, on wake and after
/// a change to `postoffice.db` or `postoffice.db-wal`; never on a schedule.
@MainActor
final class TileController: NSObject, NSWindowDelegate {
    private let paths = TilePaths(environment: ProcessInfo.processInfo.environment)
    private let defaults = UserDefaults(suiteName: TilePosition.suiteName) ?? .standard
    private let view = TileView()
    private var window: TileWindow?
    private var throttle: RefreshThrottle?
    private var watcher: Watcher?
    private var watchedHome: String?
    private var watcherState = WatcherState()

    func start() {
        let screens = NSScreen.screens
        let main = (screens.first ?? NSScreen.main)?.visibleFrame ?? .zero
        let origin = TilePosition.restore(
            from: defaults, size: NSSize(width: TileWindow.side, height: TileWindow.side),
            visibleFrames: screens.map(\.visibleFrame), mainVisibleFrame: main)
        let window = TileWindow(origin: origin)
        view.wantsLayer = true
        view.layer?.cornerRadius = TileView.cornerRadius
        view.layer?.masksToBounds = true
        window.contentView = view
        window.delegate = self
        window.orderFrontRegardless()
        self.window = window

        let binary = paths.glanceBinary
        throttle = RefreshThrottle(
            scheduler: MainQueueScheduler(),
            run: { done in GlanceRunner.runInBackground(binary: binary, completion: done) },
            onOutcome: { [weak self] outcome in self?.show(outcome) })

        startWatching()
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(didWake),
            name: NSWorkspace.didWakeNotification, object: nil)
        throttle?.refreshNow()
    }

    /// Watches the data home when it exists; a missing one is not a failure
    /// (glance then says there is no post office) and is tried again on wake.
    /// Every call records its result, so only the latest attempt can fail.
    private func startWatching() {
        guard watcher?.isRunning != true else {
            watcherState.record(.alreadyRunning)
            return
        }
        var isFolder: ObjCBool = false
        guard FileManager.default.fileExists(atPath: paths.dataHome, isDirectory: &isFolder),
            isFolder.boolValue
        else {
            watcherState.record(.dataHomeMissing)
            return
        }
        // FSEvents reports real paths, so compare against the real data home.
        let home = realPath(paths.dataHome)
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
        startWatching()
        throttle?.refreshNow()
    }

    private func show(_ outcome: GlanceOutcome) {
        view.state = watcherState.display(outcome)
    }

    func windowDidMove(_ notification: Notification) {
        guard let origin = window?.frame.origin else { return }
        TilePosition.save(origin, to: defaults)
    }
}

private func realPath(_ path: String) -> String {
    guard let resolved = realpath(path, nil) else { return path }
    defer { free(resolved) }
    return String(cString: resolved)
}
