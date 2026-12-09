import AppKit

// No Dock icon and no menu bar. SIGTERM, SIGINT and SIGHUP (window-stop.sh,
// Ctrl-C, a closed terminal) and a normal quit (the tile's ×) stop the window
// child and wait for it to be gone before the process exits. SIGUSR1 and the
// launch argument --open-window (both from window-start.sh) only ask the tile
// to open the window in the browser once it is serving.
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
if CommandLine.arguments.dropFirst().contains("--open-window") {
    controller.requestOpenWindow()
}
signal(SIGUSR1, SIG_IGN)
let openSource = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
openSource.setEventHandler {
    MainActor.assumeIsolated { controller.requestOpenWindow() }
}
openSource.resume()
controller.start()
app.run()
