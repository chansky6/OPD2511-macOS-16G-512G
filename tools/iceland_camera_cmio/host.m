// IcelandCamera Host App: activates/deactivates com.opd2511.icelandcamera.ext CMIOExtension.
#import <Cocoa/Cocoa.h>
#import <SystemExtensions/SystemExtensions.h>

static NSString *const kExtID = @"com.opd2511.icelandcamera.ext";

@interface HostDelegate : NSObject <NSApplicationDelegate, OSSystemExtensionRequestDelegate>
@property (nonatomic, assign) BOOL deactivate;
@end

@implementation HostDelegate

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    OSSystemExtensionRequest *req = self.deactivate
        ? [OSSystemExtensionRequest deactivationRequestForExtension:kExtID queue:dispatch_get_main_queue()]
        : [OSSystemExtensionRequest activationRequestForExtension:kExtID queue:dispatch_get_main_queue()];
    req.delegate = self;
    NSLog(@"[IcelandCameraHost] submitting %@ for %@", self.deactivate ? @"deactivation" : @"activation", kExtID);
    [[OSSystemExtensionManager sharedManager] submitRequest:req];
}

- (OSSystemExtensionReplacementAction)request:(OSSystemExtensionRequest *)request
                  actionForReplacingExtension:(OSSystemExtensionProperties *)existing
                                withExtension:(OSSystemExtensionProperties *)ext {
    NSLog(@"[IcelandCameraHost] replacing existing extension");
    return OSSystemExtensionReplacementActionReplace;
}

- (void)requestNeedsUserApproval:(OSSystemExtensionRequest *)request {
    NSLog(@"[IcelandCameraHost] user approval required in System Settings -> Login Items & Extensions");
}

- (void)request:(OSSystemExtensionRequest *)request didFinishWithResult:(OSSystemExtensionRequestResult)result {
    NSLog(@"[IcelandCameraHost] finished result=%ld", (long)result);
    [NSApp terminate:nil];
}

- (void)request:(OSSystemExtensionRequest *)request didFailWithError:(NSError *)error {
    NSLog(@"[IcelandCameraHost] FAILED: %@", error);
    exit(1);
}

@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        HostDelegate *del = [HostDelegate new];
        for (int i = 1; i < argc; i++) {
            if (strcmp(argv[i], "--deactivate") == 0) del.deactivate = YES;
        }
        [NSApp setDelegate:del];
        [NSApp run];
    }
    return 0;
}
