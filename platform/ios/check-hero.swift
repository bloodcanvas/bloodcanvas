// Optional regression for the default 62% night-run scene on a 1206 x 2622 iPhone 17.
// The hole of each opaque orbit must conceal all underlying foreground triangles.
import CoreGraphics
import Foundation
import ImageIO

guard CommandLine.arguments.count == 2,
      let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: CommandLine.arguments[1]) as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil), image.width == 1206, image.height == 2622,
      let context = CGContext(data: nil, width: image.width, height: image.height, bitsPerComponent: 8,
                              bytesPerRow: image.width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
else { print("Expected default iPhone 17 simulator screenshot"); exit(2) }
context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
let bytes = context.data!.assumingMemoryBound(to: UInt8.self)
func green(_ x: Int,_ y: Int) -> Int { Int(bytes[4*(y*image.width+x)+1]) }
let hole = (865..<905).flatMap { y in (660..<740).map { x in green(x,y) } }
let rim = (730..<825).map { green(745,$0) }
let contamination = hole.filter { $0 > 75 }.count
print("Bright rim",rim.max()!,"interior bleed pixels",contamination,"of",hole.count)
if rim.max()! < 170 || contamination > 20 { exit(1) }
