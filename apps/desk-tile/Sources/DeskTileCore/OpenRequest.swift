import Foundation

/// One pending "open the window when it is serving" request. It fires once,
/// at the request when the window already has a click target, else at the
/// next state that has one, and gives that state's click target. Further
/// requests while one is pending add nothing.
public struct OpenRequest: Equatable, Sendable {
    public private(set) var isPending = false

    public init() {}

    /// Records a request; returns what to open now, or nil while it waits.
    public mutating func request(state: WindowSupervisor.State) -> URL? {
        isPending = true
        return stateChanged(to: state)
    }

    /// Returns what to open when a pending request fires on this state.
    public mutating func stateChanged(to state: WindowSupervisor.State) -> URL? {
        guard isPending, let target = state.clickTarget else { return nil }
        isPending = false
        return target
    }
}
