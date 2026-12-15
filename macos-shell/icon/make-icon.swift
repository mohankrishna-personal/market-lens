// Draws the Market Lens app icon (an original mark: a lens ring magnifying a rising line)
// and writes a 1024×1024 PNG.  Usage: make-icon <output.png>
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

let size: CGFloat = 1024
guard CommandLine.arguments.count >= 2 else {
    FileHandle.standardError.write("usage: make-icon <output.png>\n".data(using: .utf8)!)
    exit(2)
}
let outputURL = URL(fileURLWithPath: CommandLine.arguments[1])

let colorSpace = CGColorSpace(name: CGColorSpace.sRGB)!
guard let ctx = CGContext(data: nil, width: Int(size), height: Int(size), bitsPerComponent: 8, bytesPerRow: 0,
                          space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
    FileHandle.standardError.write("could not create drawing context\n".data(using: .utf8)!)
    exit(1)
}

func color(_ hex: UInt32, _ alpha: CGFloat = 1) -> CGColor {
    CGColor(colorSpace: colorSpace, components: [
        CGFloat((hex >> 16) & 0xff) / 255, CGFloat((hex >> 8) & 0xff) / 255, CGFloat(hex & 0xff) / 255, alpha,
    ])!
}

// macOS icon grid: an 824 pt rounded square centred on the 1024 canvas.
let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
let tilePath = CGPath(roundedRect: tile, cornerWidth: 186, cornerHeight: 186, transform: nil)

// Soft drop shadow under the tile.
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: color(0x000000, 0.32))
ctx.addPath(tilePath)
ctx.setFillColor(color(0x1b1f4b))
ctx.fillPath()
ctx.restoreGState()

// Tile: deep indigo (top-left) to teal (bottom-right).
ctx.saveGState()
ctx.addPath(tilePath)
ctx.clip()
let background = CGGradient(colorsSpace: colorSpace,
                            colors: [color(0x1e1b5e), color(0x1f3f8f), color(0x0d9488)] as CFArray,
                            locations: [0, 0.5, 1])!
ctx.drawLinearGradient(background, start: CGPoint(x: tile.minX, y: tile.maxY),
                       end: CGPoint(x: tile.maxX, y: tile.minY), options: [])

// Gentle top sheen.
let sheen = CGGradient(colorsSpace: colorSpace,
                       colors: [color(0xffffff, 0.14), color(0xffffff, 0)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(sheen, start: CGPoint(x: tile.midX, y: tile.maxY),
                       end: CGPoint(x: tile.midX, y: tile.midY + 40), options: [])

// Faint baselines, like ruled chart paper.
ctx.setStrokeColor(color(0xffffff, 0.07))
ctx.setLineWidth(6)
for y in stride(from: CGFloat(300), through: 720, by: 140) {
    ctx.move(to: CGPoint(x: tile.minX + 90, y: y))
    ctx.addLine(to: CGPoint(x: tile.maxX - 90, y: y))
}
ctx.strokePath()

// The rising line.
let points = [
    CGPoint(x: 214, y: 318), CGPoint(x: 372, y: 452), CGPoint(x: 470, y: 384),
    CGPoint(x: 612, y: 566), CGPoint(x: 700, y: 520), CGPoint(x: 822, y: 706),
]
func linePath(_ pts: [CGPoint]) -> CGPath {
    let path = CGMutablePath()
    path.move(to: pts[0])
    for p in pts.dropFirst() { path.addLine(to: p) }
    return path
}
ctx.setLineCap(.round)
ctx.setLineJoin(.round)
ctx.addPath(linePath(points))
ctx.setStrokeColor(color(0xa7f3d0, 0.50))
ctx.setLineWidth(30)
ctx.strokePath()

// The lens: inside it the same line is drawn larger and brighter.
let lensCenter = CGPoint(x: 596, y: 540)
let lensRadius: CGFloat = 196
let lensRect = CGRect(x: lensCenter.x - lensRadius, y: lensCenter.y - lensRadius,
                      width: lensRadius * 2, height: lensRadius * 2)

ctx.saveGState()
ctx.addEllipse(in: lensRect)
ctx.clip()
let glass = CGGradient(colorsSpace: colorSpace,
                       colors: [color(0x0b1240, 0.55), color(0x0f766e, 0.35)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(glass, start: CGPoint(x: lensRect.minX, y: lensRect.maxY),
                       end: CGPoint(x: lensRect.maxX, y: lensRect.minY), options: [])
let magnify: CGFloat = 1.45
let magnified = points.map {
    CGPoint(x: lensCenter.x + ($0.x - lensCenter.x) * magnify, y: lensCenter.y + ($0.y - lensCenter.y) * magnify)
}
ctx.addPath(linePath(magnified))
ctx.setStrokeColor(color(0x6ee7b7))
ctx.setLineWidth(46)
ctx.strokePath()
// Data point at the centre of the lens.
let dot = magnified[3]
ctx.setFillColor(color(0xffffff))
ctx.fillEllipse(in: CGRect(x: dot.x - 26, y: dot.y - 26, width: 52, height: 52))
ctx.restoreGState()

// Lens ring.
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -8), blur: 22, color: color(0x000000, 0.35))
ctx.setStrokeColor(color(0xffffff))
ctx.setLineWidth(38)
ctx.strokeEllipse(in: lensRect)
ctx.restoreGState()

// Small highlight arc on the glass.
ctx.setStrokeColor(color(0xffffff, 0.45))
ctx.setLineWidth(14)
ctx.addArc(center: lensCenter, radius: lensRadius - 52, startAngle: .pi * 0.62, endAngle: .pi * 0.88, clockwise: false)
ctx.strokePath()

ctx.restoreGState()

guard let image = ctx.makeImage(),
      let destination = CGImageDestinationCreateWithURL(outputURL as CFURL, UTType.png.identifier as CFString, 1, nil) else {
    FileHandle.standardError.write("could not create the PNG\n".data(using: .utf8)!)
    exit(1)
}
CGImageDestinationAddImage(destination, image, nil)
guard CGImageDestinationFinalize(destination) else {
    FileHandle.standardError.write("could not write the PNG\n".data(using: .utf8)!)
    exit(1)
}
