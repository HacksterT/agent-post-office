import Foundation

/// Runs `<binary> glance` and reads its outcome.
public enum GlanceRunner {
    public static let timeLimit: Double = 10
    static let captureLimit = 4096

    /// Runs the binary with the one argument `glance`, this process's
    /// environment, no shell and stdin closed, capturing at most 4 KiB of
    /// stdout and of stderr. A binary that can't start, ends by a signal or
    /// runs past the time limit (it is then terminated) is a failure. Blocks.
    public static func run(binary: String, timeLimit: Double = timeLimit) -> GlanceOutcome {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: binary)
        process.arguments = ["glance"]
        process.standardInput = FileHandle.nullDevice
        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe
        let done = DispatchGroup()
        done.enter()
        process.terminationHandler = { _ in done.leave() }
        do {
            try process.run()
        } catch {
            return .failure
        }
        let stdout = Capture(stdoutPipe.fileHandleForReading, group: done)
        let stderr = Capture(stderrPipe.fileHandleForReading, group: done)
        if done.wait(timeout: .now() + timeLimit) == .timedOut {
            process.terminate()
            return .failure
        }
        guard process.terminationReason == .exit else { return .failure }
        return GlanceOutcome(
            exitStatus: process.terminationStatus, stdout: stdout.data, stderr: stderr.data)
    }

    /// Runs glance off the main thread and hands the outcome to the main thread.
    public static func runInBackground(
        binary: String, completion: @escaping @MainActor @Sendable (GlanceOutcome) -> Void
    ) {
        DispatchQueue.global(qos: .utility).async {
            let outcome = run(binary: binary)
            DispatchQueue.main.async {
                MainActor.assumeIsolated { completion(outcome) }
            }
        }
    }
}

/// Drains one pipe on its own thread, keeping only the first bytes.
private final class Capture: @unchecked Sendable {
    private let lock = NSLock()
    private var bytes = Data()

    init(_ handle: FileHandle, group: DispatchGroup) {
        group.enter()
        DispatchQueue.global(qos: .utility).async {
            while let chunk = try? handle.read(upToCount: GlanceRunner.captureLimit),
                !chunk.isEmpty
            {
                self.lock.withLock {
                    let room = GlanceRunner.captureLimit - self.bytes.count
                    if room > 0 { self.bytes.append(chunk.prefix(room)) }
                }
            }
            group.leave()
        }
    }

    var data: Data { lock.withLock { bytes } }
}
