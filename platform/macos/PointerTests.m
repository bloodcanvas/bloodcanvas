// The window here is never shown. It only gives the events a place.
#include <assert.h>
#include "Pointer.m"

@interface UiMetalView : NSView
@end
@implementation UiMetalView
- (void)resetCursorRects { [NSCursor.arrowCursor set]; }
@end

static void wear(const char *name) { bc_pointer_wear((const uint8_t *)name,strlen(name)); }

static NSEvent *moved(NSWindow *window) {
    return [NSEvent mouseEventWithType:NSEventTypeMouseMoved location:NSMakePoint(50,60) modifierFlags:0 timestamp:1
                          windowNumber:window.windowNumber context:nil eventNumber:0 clickCount:0 pressure:0];
}

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(100,100,400,300) styleMask:NSWindowStyleMaskTitled
                                                         backing:NSBackingStoreBuffered defer:NO];
        window.releasedWhenClosed = NO;

        // A pinch becomes the wheel the canvas zooms with, at the same place of the same window.
        for (NSNumber *part in @[@0.05,@-0.05]) {
            NSEvent *scroll = BCScrollOf(moved(window),part.doubleValue);
            assert(scroll.type == NSEventTypeScrollWheel && scroll.hasPreciseScrollingDeltas);
            assert(scroll.scrollingDeltaY == 240 * part.doubleValue && scroll.scrollingDeltaX == 0);
            assert(scroll.modifierFlags & NSEventModifierFlagCommand);
            assert(scroll.window == window && NSEqualPoints(scroll.locationInWindow,NSMakePoint(50,60)));
        }
        assert(!BCScrollOf(moved(window),0.001));

        for (NSString *name in @[@"ew",@"ns",@"nwse",@"nesw",@"cross",@"text",@"hand",@"grab",@"copy"]) assert(BCShape(name));
        assert(!BCShape(@"") && !BCShape(@"unknown"));
        assert(BCShape(@"nwse") != BCShape(@"nesw"));

        wear("ew");
        assert(NSCursor.currentCursor == NSCursor.resizeLeftRightCursor);
        // The host names its buttons anew. The shape comes back.
        [[[UiMetalView alloc] initWithFrame:NSMakeRect(0,0,10,10)] resetCursorRects];
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        assert(NSCursor.currentCursor == NSCursor.resizeLeftRightCursor);
        wear("");
        assert(NSCursor.currentCursor == NSCursor.arrowCursor);
        // Over a button the hand is there first, and leaving the canvas does not take it away.
        wear("cross");
        [NSCursor.pointingHandCursor set];
        wear("");
        assert(NSCursor.currentCursor == NSCursor.pointingHandCursor);
        assert(!window.visible);
        puts("Native pointer: OK");
    }
}
