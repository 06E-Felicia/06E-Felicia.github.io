// macOS JavaScript for Automation. Read the PNG from stdin and save only on request.
ObjC.import("AppKit");

function run() {
    const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
    const image = $.NSImage.alloc.initWithData(data);
    if (image.isNil()) throw Error("无法预览雷达图片。");

    const app = $.NSApplication.sharedApplication;
    app.setActivationPolicy($.NSApplicationActivationPolicyAccessory);
    const screen = $.NSScreen.mainScreen.visibleFrame.size;
    const size = image.size;
    const scale = Math.min(1, (screen.width - 100) / size.width, (screen.height - 130) / size.height);
    const margin = 12, footerHeight = 48;
    const width = Math.round(size.width * scale), height = Math.round(size.height * scale);
    const window = $.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(
        $.NSMakeRect(0, 0, width + 2 * margin, height + footerHeight + margin),
        $.NSWindowStyleMaskTitled | $.NSWindowStyleMaskClosable | $.NSWindowStyleMaskResizable,
        $.NSBackingStoreBuffered, false
    );
    window.setReleasedWhenClosed(false);
    window.setTitle("深圳雷达预警");
    window.setContentMinSize($.NSMakeSize(560, 280));
    const content = window.contentView;
    const scroll = $.NSScrollView.alloc.initWithFrame($.NSMakeRect(margin, footerHeight, width, height));
    scroll.setAutoresizingMask($.NSViewWidthSizable | $.NSViewHeightSizable);
    scroll.setHasHorizontalScroller(true);
    scroll.setHasVerticalScroller(true);
    scroll.setAutohidesScrollers(true);
    scroll.setAllowsMagnification(true);
    scroll.setMinMagnification(0.25);
    scroll.setMaxMagnification(4);
    content.addSubview(scroll);

    function fitImage() {
        const available = scroll.contentSize;
        const magnification = Math.min(1, available.width / size.width, available.height / size.height);
        scroll.setMagnification(magnification);
    }

    function copyImage() {
        const pasteboard = $.NSPasteboard.generalPasteboard;
        pasteboard.clearContents;
        pasteboard.setDataForType(data, $.NSPasteboardTypePNG);
        pasteboard.setDataForType(image.TIFFRepresentation, $.NSPasteboardTypeTIFF);
    }
    function saveImage() {
        const panel = $.NSSavePanel.savePanel;
        panel.setAllowedFileTypes(["png"]);
        panel.setNameFieldStringValue("深圳雷达预警.png");
        if (Number(panel.runModal) === Number($.NSModalResponseOK) && !data.writeToURLAtomically(panel.URL, true)) {
            const failure = $.NSAlert.alloc.init;
            failure.setMessageText("无法保存雷达图片");
            failure.runModal;
        }
    }

    const commands = [
        ["复制图片", copyImage],
        ["保存 PNG…", saveImage],
        ["放大", () => scroll.setMagnification(Math.min(scroll.maxMagnification, scroll.magnification * 1.25))],
        ["缩小", () => scroll.setMagnification(Math.max(scroll.minMagnification, scroll.magnification / 1.25))],
        ["实际大小", () => scroll.setMagnification(1)],
        ["适合窗口", fitImage]
    ];

    ObjC.registerSubclass({
        name: "RadarPreviewImageView",
        superclass: "NSImageView",
        methods: {
            "mouseDown:": {
                types: ["void", ["id"]],
                implementation: function (event) {
                    $.NSMenu.popUpContextMenuWithEventForView(this.menu, event, this);
                }
            },
            "performImageAction:": {
                types: ["void", ["id"]],
                implementation: function (sender) {
                    commands[sender.tag][1]();
                }
            },
            "windowWillClose:": {
                types: ["void", ["id"]],
                implementation: function () {
                    app.terminate(null);
                }
            }
        }
    });
    const view = $.RadarPreviewImageView.alloc.initWithFrame($.NSMakeRect(0, 0, size.width, size.height));
    view.setImage(image);
    window.setDelegate(view);
    scroll.setDocumentView(view);
    fitImage();

    const menu = $.NSMenu.alloc.init;
    const action = "performImageAction:";
    commands.forEach(([title], index) => {
        if (index === 2) menu.addItem($.NSMenuItem.separatorItem);
        const item = $.NSMenuItem.alloc.initWithTitleActionKeyEquivalent(title, action, "");
        item.setTarget(view);
        item.setTag(index);
        menu.addItem(item);
    });
    view.setMenu(menu);

    const hint = $.NSTextField.labelWithString("点击图片可复制、保存或缩放。");
    hint.setFrame($.NSMakeRect(margin, 14, 226, 20));
    content.addSubview(hint);
    const buttons = [
        [$.NSButton.buttonWithTitleTargetAction("关闭", window, "performClose:"), "w"],
        [$.NSButton.buttonWithTitleTargetAction(commands[1][0], view, action), "s"],
        [$.NSButton.buttonWithTitleTargetAction(commands[0][0], view, action), "c"]
    ];
    buttons[1][0].setTag(1);
    buttons[2][0].setTag(0);
    buttons.forEach(([button, key], index) => {
        button.setFrame($.NSMakeRect(content.frame.size.width - margin - 92 - 96 * index, 10, 92, 28));
        button.setAutoresizingMask($.NSViewMinXMargin);
        button.setKeyEquivalent(key);
        button.setKeyEquivalentModifierMask($.NSEventModifierFlagCommand);
        content.addSubview(button);
    });
    window.center;
    window.makeKeyAndOrderFront(null);
    app.activateIgnoringOtherApps(true);
    app.run;
}
