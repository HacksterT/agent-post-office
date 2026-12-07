import CoreServices
import Foundation

/// Watches one folder with FSEvents, file-level events, delivered on the main
/// queue. Each event's path goes to `onPath`.
@MainActor
final class Watcher {
    private let onPath: @MainActor (String) -> Void
    private var stream: FSEventStreamRef?

    init(onPath: @escaping @MainActor (String) -> Void) {
        self.onPath = onPath
    }

    var isRunning: Bool { stream != nil }

    /// Starts watching `folder`; false when the stream can't be made or started.
    func start(folder: String) -> Bool {
        var context = FSEventStreamContext(
            version: 0, info: Unmanaged.passUnretained(self).toOpaque(),
            retain: nil, release: nil, copyDescription: nil)
        let callback: FSEventStreamCallback = { _, info, count, paths, _, _ in
            guard let info else { return }
            let watcher = Unmanaged<Watcher>.fromOpaque(info).takeUnretainedValue()
            let list = Unmanaged<CFArray>.fromOpaque(paths).takeUnretainedValue() as NSArray
            let changed = (0..<count).compactMap { list[$0] as? String }
            MainActor.assumeIsolated {
                for path in changed { watcher.onPath(path) }
            }
        }
        let flags = UInt32(
            kFSEventStreamCreateFlagFileEvents | kFSEventStreamCreateFlagUseCFTypes
                | kFSEventStreamCreateFlagNoDefer)
        guard
            let created = FSEventStreamCreate(
                nil, callback, &context, [folder] as CFArray,
                FSEventStreamEventId(kFSEventStreamEventIdSinceNow), 0, flags)
        else { return false }
        FSEventStreamSetDispatchQueue(created, DispatchQueue.main)
        guard FSEventStreamStart(created) else {
            FSEventStreamInvalidate(created)
            FSEventStreamRelease(created)
            return false
        }
        stream = created
        return true
    }
}
