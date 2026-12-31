#import <UIKit/UIKit.h>
#import "BloodViewController.h"

@interface CanvasSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation CanvasSceneDelegate
- (void)scene:(UIScene *)scene
        willConnectToSession:(UISceneSession *)session
        options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    NSFileManager *files = NSFileManager.defaultManager;
    NSError *error = nil;
    NSURL *folder = [files URLForDirectory:NSApplicationSupportDirectory
                                 inDomain:NSUserDomainMask
                        appropriateForURL:nil
                                   create:YES
                                    error:&error];
    if (!folder) {
        NSLog(@"Cannot open Blood Canvas storage: %@", error);
        return;
    }
    NSURL *snapshot = [folder URLByAppendingPathComponent:@"state.json"];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [[BloodViewController alloc] initWithSnapshotURL:snapshot];
    [self.window makeKeyAndVisible];
}
@end

@interface CanvasAppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation CanvasAppDelegate
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(CanvasAppDelegate.class));
    }
}
