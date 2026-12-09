import Foundation

/// How a postoffice run that exited on its own ended: its status and the
/// first bytes of its output.
struct Finished {
    let exitStatus: Int32
    let stdout: Data
    let stderr: Data
}

/// Runs `<binary> glance` and reads its outcome.
public enum GlanceRunner {
    public static let timeLimit: Double = 10
    static let captureLimit = 4096

    /// Runs `<binary> glance`. A binary that can't start, ends by a signal or
    /// runs past the time limit is a failure. Blocks.
    public static func run(binary: String, timeLimit: Double = timeLimit) -> GlanceOutcome {
        guard let finished = run(binary: binary, argument: "glance", timeLimit: timeLimit)
        else { return .failure }
        return GlanceOutcome(
            exitStatus: finished.exitStatus, stdout: finished.stdout, stderr: finished.stderr)
    }

    /// Runs the binary with the one argument given, this process's
    /// environment, no shell and stdin closed, capturing at most 4 KiB of
    /// stdout and of stderr. Gives nil for a binary that can't start, ends by
    /// a signal or runs past the time limit (it is then terminated). Blocks.
    static func run(binary: String, argument: String, timeLimit: Double) -> Finished? {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: binary)
        process.arguments = [argument]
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
            return nil
        }
        let stdout = Capture(stdoutPipe.fileHandleForReading, group: done)
        let stderr = Capture(stderrPipe.fileHandleForReading, group: done)
        if done.wait(timeout: .now() + timeLimit) == .timedOut {
            process.terminate()
            return nil
        }
        guard process.terminationReason == .exit else { return nil }
        return Finished(
            exitStatus: process.terminationStatus, stdout: stdout.data, stderr: stderr.data)
    }

    /// Runs glance off the main thread and hands the outcome to the main thread.
    public static func runInBackground(
        binary: String, completion: @escaping @MainActor @Sendable (GlanceOutcome) -> Void
    ) {
        inBackground({ run(binary: binary) }, completion: completion)
    }

    /// Runs `work` off the main thread and hands its result to the main thread.
    static func inBackground<Result: Sendable>(
        _ work: @escaping @Sendable () -> Result,
        completion: @escaping @MainActor @Sendable (Result) -> Void
    ) {
        DispatchQueue.global(qos: .utility).async {
            let result = work()
            DispatchQueue.main.async {
                MainActor.assumeIsolated { completion(result) }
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
