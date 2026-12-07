import AppKit

// No Dock icon and no menu bar. SIGTERM, SIGINT and SIGHUP (launchctl bootout,
// Ctrl-C, a closed terminal) and a normal quit stop the window child and wait
// for it to be gone before the process exits.
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = TileController()
app.delegate = controller
let signalSources = [SIGTERM, SIGINT, SIGHUP].map { number in
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    source.setEventHandler {
        MainActor.assumeIsolated { controller.stopWindow() }
        exit(0)
    }
    source.resume()
    return source
}
controller.start()
app.run()
