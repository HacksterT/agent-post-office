// swift-tools-version:6.0
import PackageDescription

let package = Package(
    name: "desk-tile",
    platforms: [.macOS(.v14)],
    targets: [
        .target(name: "DeskTileCore"),
        .executableTarget(name: "desk-tile", dependencies: ["DeskTileCore"]),
        .testTarget(name: "DeskTileCoreTests", dependencies: ["DeskTileCore"]),
    ]
)
