#import "Files.m"
#include <assert.h>

static void checkImage(NSURL *dir) {
    // Red upper half, half-transparent blue lower half. Catch flipped rows, BGRA,
    // and premultiplied samples leaking into the straight RGBA transfer format.
    uint8_t rgba[] = {255,0,0,255,255,0,0,255,0,0,128,128,0,0,128,128};
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba,2,2,8,8,space,kCGBitmapByteOrder32Big | kCGImageAlphaPremultipliedLast);
    CGImageRef image = CGBitmapContextCreateImage(ctx);
    NSURL *url = [dir URLByAppendingPathComponent:@"测试.png"];
    CGImageDestinationRef dest = CGImageDestinationCreateWithURL((__bridge CFURLRef)url,CFSTR("public.png"),1,NULL);
    CGImageDestinationAddImage(dest,image,NULL);
    assert(CGImageDestinationFinalize(dest));
    CFRelease(dest);
    CGImageRelease(image);
    CGContextRelease(ctx);
    CGColorSpaceRelease(space);
    NSData *payload = BCRead(url, @"bc-import/image");
    assert(payload && payload.length <= 8*1024*1024);
    NSDictionary *r = [NSJSONSerialization JSONObjectWithData:payload options:0 error:nil];
    assert([r[@"w"] intValue] == 2 && [r[@"h"] intValue] == 2);
    assert([r[@"image"] hasPrefix:@"data:image/png;base64,iVBORw0KGgo"]);
    NSArray *samples = r[@"preview"];
    assert(samples.count == 1089);
    assert([samples.firstObject unsignedIntValue] == 0xff0000ffu);
    assert([samples.lastObject unsignedIntValue] == 0x0000ff80u);
}

static void checkPaste(NSURL *dir) {
    // A pasteboard of its own: the person's clipboard is left alone.
    NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];
    [board clearContents];
    assert(!BCPasted(board));
    [board setString:@"只有文字" forType:NSPasteboardTypeString];
    assert(!BCPasted(board));
    NSURL *file = [dir URLByAppendingPathComponent:@"测试.png"];
    NSData *png = [NSData dataWithContentsOfURL:file];
    for (int k = 0; k < 3; k++) {
        [board clearContents];
        if (k == 0) [board setData:png forType:NSPasteboardTypePNG];
        if (k == 1) [board setData:[[[NSImage alloc] initWithData:png] TIFFRepresentation] forType:NSPasteboardTypeTIFF];
        if (k == 2) [board writeObjects:@[file]];
        NSData *payload = BCPasted(board);
        assert(payload);
        NSDictionary *r = [NSJSONSerialization JSONObjectWithData:payload options:0 error:nil];
        assert([r[@"w"] intValue] == 2 && [r[@"image"] hasPrefix:@"data:image/png;base64,iVBORw0KGgo"]);
    }
    [board releaseGlobally];
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        assert(argc == 2);
        NSURL *dir = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES];
        checkImage(dir);
        checkPaste(dir);
        NSURL *url = [dir URLByAppendingPathComponent:@"项目.json"];
        NSData *bytes = [@"{\"name\":\"设计稿\"}" dataUsingEncoding:NSUTF8StringEncoding];
        assert(BCWrite(url,bytes));
        for (NSString *kind in @[@"bc-import/board",@"bc-import/project",@"bc-import/reviews"]) {
            assert([BCRead(url,kind) isEqualToData:bytes]);
        }
        assert(!BCRead(url,@"bc-import/image"));
        assert(!BCRead(url,@"bc-import/unknown"));
        assert(!BCRead(dir,@"bc-import/project"));
        assert(BCWrite(url,[NSMutableData dataWithLength:1024*1024+1]));
        assert(!BCRead(url,@"bc-import/reviews"));
        assert(BCRead(url,@"bc-import/project"));
        assert(!BCWrite(dir,bytes));
        assert(!bc_files_take(NULL,0));
        puts("Native files: OK");
    }
}
