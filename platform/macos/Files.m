// Main-thread host adapter. The editor sees an asset answer, never a file path.
#import <AppKit/AppKit.h>
#import <ImageIO/ImageIO.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

static const NSUInteger MiB = 1024 * 1024;
static NSData *pending;

static NSArray<NSNumber *> *BCSample(CGImageRef image) {
    uint8_t rgba[33 * 33 * 4] = {0};
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba,33,33,8,33*4,space,
        kCGBitmapByteOrder32Big | kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(space);
    if (!ctx) return nil;
    CGContextSetInterpolationQuality(ctx,kCGInterpolationHigh);
    CGContextDrawImage(ctx,CGRectMake(0,0,33,33),image);
    CGContextRelease(ctx);
    NSMutableArray *out = [NSMutableArray arrayWithCapacity:1089];
    for (size_t i = 0; i < sizeof rgba; i += 4) {
        uint32_t alpha = rgba[i+3];
        uint32_t value = 0;
        for (size_t c = 0; c < 3; c++) {
            uint32_t channel = alpha ? (rgba[i+c]*255u+alpha/2)/alpha : 0;
            value = (value << 8) | MIN(channel,255u);
        }
        [out addObject:@((value << 8) | alpha)];
    }
    return out;
}

static NSData *BCEncode(CGImageRef image) {
    NSMutableData *png = [NSMutableData data];
    CGImageDestinationRef dest = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)png,CFSTR("public.png"),1,NULL);
    if (!dest) return nil;
    CGImageDestinationAddImage(dest,image,NULL);
    bool ok = CGImageDestinationFinalize(dest);
    CFRelease(dest);
    if (!ok || png.length > 6*MiB) return nil;
    NSArray *samples = BCSample(image);
    if (!samples) return nil;
    NSString *data = [@"data:image/png;base64," stringByAppendingString:[png base64EncodedStringWithOptions:0]];
    NSDictionary *r = @{@"w":@(CGImageGetWidth(image)),@"h":@(CGImageGetHeight(image)),
                        @"image":data,@"preview":samples};
    NSData *payload = [NSJSONSerialization dataWithJSONObject:r options:0 error:NULL];
    return payload.length <= 8*MiB ? payload : nil;
}

static NSData *BCImage(CGImageSourceRef src) {
    if (!src) return nil;
    NSString *uti = (__bridge NSString *)CGImageSourceGetType(src);
    NSData *result = nil;
    if ([uti isEqual:UTTypePNG.identifier] || [uti isEqual:UTTypeJPEG.identifier] || [uti isEqual:UTTypeWebP.identifier] ||
        [uti isEqual:UTTypeTIFF.identifier]) {
        // ImageIO decodes the first frame and applies EXIF orientation. Try smaller
        // projections if a full PNG would exceed the editor's transfer limit.
        for (int edge = 8192; edge >= 512; edge /= 2) {
            @autoreleasepool {
                NSDictionary *options = @{
                    (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways:@YES,
                    (__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform:@YES,
                    (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize:@(edge)
                };
                CGImageRef image = CGImageSourceCreateThumbnailAtIndex(src,0,(__bridge CFDictionaryRef)options);
                if (!image) break;
                result = BCEncode(image);
                CGImageRelease(image);
            }
            if (result) break;
        }
    }
    CFRelease(src);
    return result;
}

static NSData *BCRead(NSURL *url,NSString *kind) {
    BOOL image = [kind isEqual:@"bc-import/image"];
    NSUInteger limit = 0;
    if (image) limit = 64*MiB;
    else if ([kind isEqual:@"bc-import/project"]) limit = 16*MiB;
    else if ([kind isEqual:@"bc-import/board"]) limit = 16*MiB;
    else if ([kind isEqual:@"bc-import/reviews"]) limit = MiB;
    if (!limit || !url.isFileURL) return nil;
    NSNumber *regular = nil, *size = nil;
    if (![url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:NULL] || !regular.boolValue ||
        ![url getResourceValue:&size forKey:NSURLFileSizeKey error:NULL] || !size.unsignedLongLongValue ||
        size.unsignedLongLongValue > limit) return nil;
    if (image) {
        UTType *type = nil;
        [url getResourceValue:&type forKey:NSURLContentTypeKey error:NULL];
        if ([type conformsToType:UTTypeTIFF]) return nil;
        return BCImage(CGImageSourceCreateWithURL((__bridge CFURLRef)url,NULL));
    }
    NSData *data = [NSData dataWithContentsOfURL:url options:0 error:NULL];
    return data.length <= limit ? data : nil;
}

static BOOL BCWrite(NSURL *url, NSData *bytes) {
    return url.isFileURL && [bytes writeToURL:url options:NSDataWritingAtomic error:NULL];
}

// A picture copied anywhere, or one picture file copied in the Finder. Programs that copy pixels
// give PNG, and older ones TIFF.
static NSData *BCPasted(NSPasteboard *board) {
    NSArray<NSURL *> *files = [board readObjectsForClasses:@[NSURL.class]
        options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}];
    if (files.count) return files.count == 1 ? BCRead(files[0],@"bc-import/image") : nil;
    for (NSPasteboardType type in @[NSPasteboardTypePNG,NSPasteboardTypeTIFF]) {
        NSData *data = [board dataForType:type];
        if (data.length && data.length <= 64*MiB) return BCImage(CGImageSourceCreateWithData((__bridge CFDataRef)data,NULL));
    }
    return nil;
}

// 0 = success, 1 = cancelled, 2 = failed. Access is synchronous on the
// window thread, with exactly one outstanding transfer between open and take.
uint32_t bc_files_open(const uint8_t *name, size_t count, uint64_t *length) {
    @autoreleasepool {
        pending = nil;
        *length = 0;
        NSString *kind = [[NSString alloc] initWithBytes:name length:count encoding:NSUTF8StringEncoding];
        if ([kind isEqual:@"bc-import/clip"]) {
            pending = BCPasted(NSPasteboard.generalPasteboard);
            *length = pending.length;
            return pending.length ? 0 : 1;
        }
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.allowsMultipleSelection = NO;
        panel.canChooseDirectories = NO;
        panel.canChooseFiles = YES;
        panel.allowedContentTypes = [kind isEqual:@"bc-import/image"] ?
            @[UTTypePNG,UTTypeJPEG,UTTypeWebP] : @[UTTypeJSON,UTTypePlainText];
        if ([panel runModal] != NSModalResponseOK) return 1;
        pending = BCRead(panel.URL,kind);
        if (!pending.length) return 2;
        *length = pending.length;
        return 0;
    }
}

uint64_t bc_files_now(void) {
    return (uint64_t)([NSDate date].timeIntervalSince1970*1000.0);
}

int32_t bc_files_zone(void) {
    return (int32_t)(NSTimeZone.localTimeZone.secondsFromGMT/60);
}

bool bc_files_take(uint8_t *dst, size_t length) {
    bool ok = pending && dst && pending.length == length;
    if (ok) memcpy(dst,pending.bytes,length);
    pending = nil;
    return ok;
}

uint32_t bc_files_save(const uint8_t *name, size_t count, const uint8_t *bytes, size_t length) {
    @autoreleasepool {
        NSString *kind = [[NSString alloc] initWithBytes:name length:count encoding:NSUTF8StringEncoding];
        NSDictionary *formats = @{@"bc-save/project":@"project.json",@"bc-save/board":@"board.json",
                                  @"bc-save/html":@"prototype.html",@"bc-save/svg":@"board.svg"};
        NSString *filename = formats[kind], *page = @"bc-save/html/";
        // Only a name, never a way to another folder.
        if ([kind hasPrefix:page]) filename = [kind substringFromIndex:page.length].lastPathComponent;
        if ([kind hasPrefix:page] && ![filename.pathExtension isEqual:@"html"]) filename = formats[@"bc-save/html"];
        if (!filename || !length) return 2;
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.canCreateDirectories = YES;
        panel.allowedContentTypes = @[[UTType typeWithFilenameExtension:filename.pathExtension]];
        panel.nameFieldStringValue = filename;
        if ([panel runModal] != NSModalResponseOK) return 1;
        NSData *data = [NSData dataWithBytesNoCopy:(void *)bytes length:length freeWhenDone:NO];
        return BCWrite(panel.URL,data) ? 0 : 2;
    }
}
