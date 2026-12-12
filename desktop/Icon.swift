import Cocoa

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: destination, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let image = NSImage(size: NSSize(width: pixels, height: pixels))
        image.lockFocus()
        let unit = CGFloat(pixels) / 1024
        let transform = NSAffineTransform()
        transform.scale(by: unit)
        transform.concat()
        let plate = NSBezierPath(roundedRect: NSRect(x: 64, y: 64, width: 896, height: 896), xRadius: 204, yRadius: 204)
        NSGradient(starting: NSColor(calibratedRed: 0.10, green: 0.47, blue: 0.37, alpha: 1),
                   ending: NSColor(calibratedRed: 0.035, green: 0.23, blue: 0.21, alpha: 1))!.draw(in: plate, angle: -72)
        for lane in [CGFloat(-1), CGFloat(1)] {
            let path = NSBezierPath()
            let rise = lane * 260
            path.move(to: NSPoint(x: 190, y: 512))
            path.curve(to: NSPoint(x: 512, y: 512), controlPoint1: NSPoint(x: 247, y: 512 + rise), controlPoint2: NSPoint(x: 379, y: 512 + rise))
            path.curve(to: NSPoint(x: 834, y: 512), controlPoint1: NSPoint(x: 645, y: 512 - rise), controlPoint2: NSPoint(x: 777, y: 512 - rise))
            (lane < 0 ? NSColor(calibratedRed: 0.40, green: 0.84, blue: 0.70, alpha: 1) : NSColor.white).setStroke()
            path.lineWidth = 72
            path.lineCapStyle = .round
            path.stroke()
        }
        NSColor.white.setFill()
        for x in [190, 834] {
            NSBezierPath(ovalIn: NSRect(x: x - 65, y: 447, width: 130, height: 130)).fill()
        }
        image.unlockFocus()
        let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
        let name = "icon_\(size)x\(size)\(scale == 2 ? "@2x" : "").png"
        try bitmap.representation(using: .png, properties: [:])!.write(to: destination.appendingPathComponent(name))
    }
}
