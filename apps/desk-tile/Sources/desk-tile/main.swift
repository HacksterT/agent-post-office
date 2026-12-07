import AppKit

// No Dock icon and no menu bar; SIGTERM and Ctrl-C end the process as usual.
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = TileController()
controller.start()
app.run()
