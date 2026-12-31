// The pointer over the canvas, and pinches. Blood's host shows a hand over buttons and lets a pinch go by.
#import <AppKit/AppKit.h>
#import <objc/runtime.h>

static NSCursor *worn;
static id listener;

static NSCursor *BCDiagonal(NSCursorFrameResizePosition from) {
    if (@available(macOS 15.0,*)) {
        return [NSCursor frameResizeCursorFromPosition:from inDirections:NSCursorFrameResizeDirectionsAll];
    }
    return NSCursor.crosshairCursor;
}

static NSCursor *BCShape(NSString *name) {
    if ([name isEqual:@"ew"]) return NSCursor.resizeLeftRightCursor;
    if ([name isEqual:@"ns"]) return NSCursor.resizeUpDownCursor;
    if ([name isEqual:@"nwse"]) return BCDiagonal(NSCursorFrameResizePositionTopLeft);
    if ([name isEqual:@"nesw"]) return BCDiagonal(NSCursorFrameResizePositionTopRight);
    if ([name isEqual:@"cross"]) return NSCursor.crosshairCursor;
    if ([name isEqual:@"text"]) return NSCursor.IBeamCursor;
    if ([name isEqual:@"hand"]) return NSCursor.openHandCursor;
    if ([name isEqual:@"grab"]) return NSCursor.closedHandCursor;
    if ([name isEqual:@"copy"]) return NSCursor.dragCopyCursor;
    return nil;
}

// The canvas zooms with the Command key and a precise wheel, 240 points for as much again.
static NSEvent *BCScrollOf(NSEvent *event,CGFloat magnification) {
    int64_t points = llround(magnification * 240);
    CGEventRef from = event.CGEvent;
    if (!points || !from) return nil;
    CGEventRef copy = CGEventCreateCopy(from);
    if (!copy) return nil;
    CGEventSetType(copy,kCGEventScrollWheel);
    CGEventSetFlags(copy,kCGEventFlagMaskCommand);
    CGEventSetIntegerValueField(copy,kCGScrollWheelEventIsContinuous,1);
    CGEventSetIntegerValueField(copy,kCGScrollWheelEventPointDeltaAxis2,0);
    CGEventSetIntegerValueField(copy,kCGScrollWheelEventPointDeltaAxis1,points);
    NSEvent *scroll = [NSEvent eventWithCGEvent:copy];
    CFRelease(copy);
    return scroll;
}

// Small steps add up: what is less than a point waits for the next one.
static CGFloat rest;

static NSEvent *BCHeard(NSEvent *event) {
    if (event.type != NSEventTypeMagnify) { [worn set]; return event; }
    if (event.phase == NSEventPhaseBegan) rest = 0;
    CGFloat all = event.magnification + rest;
    NSEvent *scroll = BCScrollOf(event,all);
    rest = scroll ? all - llround(all * 240) / 240.0 : all;
    if (scroll) [NSApp postEvent:scroll atStart:NO];
    return nil;
}

// AppKit goes back to the arrow whenever the host names the places of its buttons anew.
static void BCKeepShape(void) {
    Class view = NSClassFromString(@"UiMetalView");
    SEL name = @selector(resetCursorRects);
    Method method = view ? class_getInstanceMethod(view,name) : NULL;
    if (!method) return;
    void (*before)(id,SEL) = (void (*)(id,SEL))method_getImplementation(method);
    IMP after = imp_implementationWithBlock(^(id self) {
        before(self,name);
        if (worn) dispatch_async(dispatch_get_main_queue(),^{ [worn set]; });
    });
    if (!class_addMethod(view,name,after,method_getTypeEncoding(method))) method_setImplementation(method,after);
}

void bc_pointer_wear(const uint8_t *name,size_t len) {
    @autoreleasepool {
        if (!listener) {
            BCKeepShape();
            listener = [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskMagnify | NSEventMaskMouseMoved | NSEventMaskLeftMouseDragged
                                                             handler:^NSEvent *(NSEvent *event) { return BCHeard(event); }];
        }
        NSString *shape = [[NSString alloc] initWithBytes:name length:len encoding:NSUTF8StringEncoding];
        NSCursor *next = BCShape(shape);
        // The hand of a button may be there already. It stays.
        if (!next && worn && NSCursor.currentCursor == worn) [NSCursor.arrowCursor set];
        worn = next;
        [worn set];
    }
}
