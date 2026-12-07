import Foundation

/// Starts `<binary> window` as a child process.
public struct ProcessWindowLauncher: WindowLauncher {
    nonisolated static let lineLimit = 4096
    public nonisolated static let killDelay: Double = 5

    public let binary: String

    public init(binary: String) {
        self.binary = binary
    }

    /// Runs the binary with the one argument `window`, this process's
    /// environment, no shell and stdin from `/dev/null`. Each pipe is read on
    /// its own thread, line by line, each line cut at 4 KiB: stdout's first
    /// line is handed over and the rest discarded, stderr's lines are handed
    /// over up to uvicorn's `Uvicorn running on` and the rest discarded. The
    /// end is reported after both pipes close; a binary that can't start ends
    /// as `failedToStart`.
    public func launch(_ handlers: WindowChildHandlers) -> WindowChild {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: binary)
        process.arguments = ["window"]
        process.standardInput = FileHandle.nullDevice
        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe
        let state = ChildState()
        let done = DispatchGroup()
        done.enter()
        process.terminationHandler = { finished in
            let end: ChildEnd =
                finished.terminationReason == .exit
                ? .exited(finished.terminationStatus) : .signalled(finished.terminationStatus)
            state.finish(end)
            done.leave()
        }
        do {
            try process.run()
        } catch {
            state.finish(.failedToStart)
            DispatchQueue.main.async {
                MainActor.assumeIsolated { handlers.ended(.failedToStart) }
            }
            return ProcessWindowChild(pid: nil, state: state)
        }
        readLines(stdoutPipe.fileHandleForReading, group: done) { line in
            deliver(line, to: handlers.stdoutLine)
            return false
        }
        readLines(stderrPipe.fileHandleForReading, group: done) { line in
            deliver(line, to: handlers.stderrLine)
            return !line.contains("Uvicorn running on")
        }
        done.notify(queue: .main) {
            MainActor.assumeIsolated { handlers.ended(state.end ?? .failedToStart) }
        }
        return ProcessWindowChild(pid: process.processIdentifier, state: state)
    }
}

private func deliver(_ line: String, to handler: @escaping @MainActor @Sendable (String) -> Void) {
    DispatchQueue.main.async {
        MainActor.assumeIsolated { handler(line) }
    }
}

/// Reads `handle` to its end on a background thread, passing each line
/// (with its `\n`, cut at the line limit) to `take` while `take` returns
/// true; after that the bytes are read and discarded.
private func readLines(
    _ handle: FileHandle, group: DispatchGroup, take: @escaping @Sendable (String) -> Bool
) {
    group.enter()
    DispatchQueue.global(qos: .utility).async {
        var line = Data()
        var overLimit = false
        var taking = true
        var buffer = [UInt8](repeating: 0, count: ProcessWindowLauncher.lineLimit)
        // read(2) returns what the pipe holds, where FileHandle.read(upToCount:)
        // would wait for a full buffer.
        while true {
            let count = buffer.withUnsafeMutableBytes {
                read(handle.fileDescriptor, $0.baseAddress, $0.count)
            }
            if count < 0, errno == EINTR { continue }
            guard count > 0 else { break }
            for byte in buffer[..<count] where taking {
                if byte == UInt8(ascii: "\n") {
                    if !overLimit {
                        line.append(byte)
                        taking = take(String(decoding: line, as: UTF8.self))
                    }
                    line.removeAll(keepingCapacity: true)
                    overLimit = false
                } else if !overLimit {
                    if line.count < ProcessWindowLauncher.lineLimit {
                        line.append(byte)
                    } else {
                        taking = take(String(decoding: line, as: UTF8.self))
                        line.removeAll(keepingCapacity: true)
                        overLimit = true
                    }
                }
            }
        }
        if taking, !overLimit, !line.isEmpty {
            _ = take(String(decoding: line, as: UTF8.self))
        }
        group.leave()
    }
}

/// Whether the child is gone and how it ended, shared with its threads.
private final class ChildState: @unchecked Sendable {
    private let lock = NSLock()
    private var ending: ChildEnd?
    private let gone = DispatchSemaphore(value: 0)

    func finish(_ end: ChildEnd) {
        lock.withLock { ending = end }
        gone.signal()
    }

    var end: ChildEnd? { lock.withLock { ending } }

    func wait(timeout: Double) -> Bool {
        if end != nil { return true }
        guard gone.wait(timeout: .now() + timeout) == .success else { return false }
        // Leave the signal for any later wait.
        gone.signal()
        return true
    }
}

/// A running window child: SIGTERM on `terminate`, then SIGKILL if it is
/// still alive 5 seconds later.
@MainActor
private final class ProcessWindowChild: WindowChild {
    private let pid: pid_t?
    private let state: ChildState
    private var terminated = false

    init(pid: pid_t?, state: ChildState) {
        self.pid = pid
        self.state = state
    }

    func terminate() {
        guard let pid, !terminated, state.end == nil else { return }
        terminated = true
        kill(pid, SIGTERM)
        let state = self.state
        // Off the main queue, so it still fires while the main thread waits.
        DispatchQueue.global(qos: .utility).asyncAfter(
            deadline: .now() + ProcessWindowLauncher.killDelay
        ) {
            if state.end == nil { kill(pid, SIGKILL) }
        }
    }

    func waitUntilGone(timeout: Double) -> Bool {
        state.wait(timeout: timeout)
    }
}
