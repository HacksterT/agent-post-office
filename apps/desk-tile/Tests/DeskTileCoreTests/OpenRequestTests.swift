import Foundation
import Testing

@testable import DeskTileCore

@Suite struct OpenRequestTests {
    static let keyed = URL(string: "http://127.0.0.1:7312/?key=Sekret_key-1")!

    @Test func noRequestOpensNothing() {
        var request = OpenRequest()
        #expect(request.stateChanged(to: .serving(Self.keyed)) == nil)
        #expect(request.stateChanged(to: .elsewhere) == nil)
    }

    @Test func aRequestWhileServingOpensTheKeyedLinkAtOnce() {
        var request = OpenRequest()
        #expect(request.request(state: .serving(Self.keyed)) == Self.keyed)
        #expect(!request.isPending)
    }

    @Test func aRequestWhileElsewhereOpensTheUnkeyedPageAtOnce() {
        var request = OpenRequest()
        #expect(request.request(state: .elsewhere) == WindowSupervisor.elsewhereLink)
        #expect(!request.isPending)
    }

    @Test func aRequestWaitsThroughStartingAndStoppedForServing() {
        var request = OpenRequest()
        #expect(request.request(state: .starting) == nil)
        #expect(request.stateChanged(to: .stopped) == nil)
        #expect(request.stateChanged(to: .starting) == nil)
        #expect(request.isPending)
        #expect(request.stateChanged(to: .serving(Self.keyed)) == Self.keyed)
        #expect(!request.isPending)
    }

    @Test func aWaitingRequestFiresOnElsewhere() {
        var request = OpenRequest()
        #expect(request.request(state: .stopped) == nil)
        #expect(request.stateChanged(to: .elsewhere) == WindowSupervisor.elsewhereLink)
    }

    @Test func aRequestFiresOnceOnly() {
        var request = OpenRequest()
        _ = request.request(state: .starting)
        #expect(request.stateChanged(to: .serving(Self.keyed)) == Self.keyed)
        #expect(request.stateChanged(to: .stopped) == nil)
        #expect(request.stateChanged(to: .serving(Self.keyed)) == nil)
        #expect(request.stateChanged(to: .elsewhere) == nil)
    }

    @Test func twoRequestsWhilePendingOpenOnce() {
        var request = OpenRequest()
        #expect(request.request(state: .starting) == nil)
        #expect(request.request(state: .starting) == nil)
        #expect(request.stateChanged(to: .serving(Self.keyed)) == Self.keyed)
        #expect(request.stateChanged(to: .serving(Self.keyed)) == nil)
    }

    @Test func aNewRequestAfterOneFiredOpensAgain() {
        var request = OpenRequest()
        #expect(request.request(state: .serving(Self.keyed)) == Self.keyed)
        #expect(request.request(state: .serving(Self.keyed)) == Self.keyed)
    }
}
