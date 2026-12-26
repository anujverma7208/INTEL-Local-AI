
import sys
import ctypes
import os

from ctypes import wintypes

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QTimer
)

from PySide6.QtWidgets import QApplication

from ui import IntelWindow, acquire_instance_guard


# ==========================================
# GLOBAL SHORTCUT CONFIGURATION
# ==========================================

HOTKEY_ID = 1001

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

VK_SPACE = 0x20

WM_HOTKEY = 0x0312

HOTKEY_MODIFIERS = (
    MOD_CONTROL
    | MOD_ALT
    | MOD_NOREPEAT
)

HOTKEY_KEY = VK_SPACE

HOTKEY_NAME = "Ctrl + Alt + Space"


# ==========================================
# WINDOWS NATIVE HOTKEY INTERFACE
# ==========================================

user32 = ctypes.WinDLL(
    "user32",
    use_last_error=True
)

user32.RegisterHotKey.argtypes = [
    wintypes.HWND,
    ctypes.c_int,
    wintypes.UINT,
    wintypes.UINT
]

user32.RegisterHotKey.restype = wintypes.BOOL

user32.UnregisterHotKey.argtypes = [
    wintypes.HWND,
    ctypes.c_int
]

user32.UnregisterHotKey.restype = wintypes.BOOL


# ==========================================
# INTEL GLOBAL ACTIVATION ENGINE
# ==========================================

class GlobalHotkey(QAbstractNativeEventFilter):

    def __init__(self, window):

        super().__init__()

        self.window = window

        self.registered = False

    # ======================================
    # REGISTER SHORTCUT
    # ======================================

    def register(self):

        success = user32.RegisterHotKey(
            None,
            HOTKEY_ID,
            HOTKEY_MODIFIERS,
            HOTKEY_KEY
        )

        if success:

            self.registered = True

            print(
                "[INTEL:HOTKEY] Global shortcut active."
            )

            print(
                f"[INTEL:HOTKEY] {HOTKEY_NAME}"
            )

        else:

            error = ctypes.get_last_error()

            print(
                "[INTEL:HOTKEY] Registration failed."
            )

            print(
                f"[INTEL:HOTKEY] Windows error: {error}"
            )

            print(
                "[INTEL:HOTKEY] Shortcut may already be in use."
            )

        return bool(success)

    # ======================================
    # RECEIVE WINDOWS HOTKEY EVENTS
    # ======================================

    def nativeEventFilter(
        self,
        event_type,
        message
    ):

        if (
            self.registered
            and bytes(event_type) in (
                b"windows_generic_MSG",
                b"windows_dispatcher_MSG"
            )
        ):

            msg = wintypes.MSG.from_address(
                int(message)
            )

            if (
                msg.message == WM_HOTKEY
                and msg.wParam == HOTKEY_ID
            ):

                QTimer.singleShot(
                    0,
                    self.activate_intel
                )

                return True, 0

        return False, 0

    # ======================================
    # ACTIVATE OR COLLAPSE INTEL
    # ======================================

    def activate_intel(self):

        window = self.window

        if window.closing:
            return

        # Do not interrupt an active screen capture.

        if window.pending_capture is not None:
            return

        overlay = window.overlay

        # A hidden tray resident has no visible minimized main window yet.
        if window.in_tray:
            window.show_wake_window()
            QTimer.singleShot(100,self.expand_assistant)
            return

        # If main window is open, minimize it.

        if not window.isMinimized():

            window.showMinimized()

            QTimer.singleShot(
                100,
                self.expand_assistant
            )

            return

        # If overlay is currently hidden,
        # display and expand it.

        if not overlay.isVisible():

            self.expand_assistant()

            return

        # Toggle between collapsed and expanded.

        if overlay.expanded:

            overlay.toggle_panel()

            print("[INTEL:HOTKEY] Assistant collapsed.")

        else:

            self.expand_assistant()

    # ======================================
    # EXPAND FLOATING ASSISTANT
    # ======================================

    def expand_assistant(self):

        window = self.window

        if (
            window.closing
            or not window.isMinimized()
            or window.pending_capture is not None
        ):
            return

        overlay = window.overlay

        if not overlay.isVisible() or overlay.hiding:

            overlay.present()

        if not overlay.expanded:

            overlay.toggle_panel()

        overlay.raise_()
        overlay.activateWindow()

        print("[INTEL:HOTKEY] Assistant activated.")

    # ======================================
    # RELEASE SHORTCUT ON EXIT
    # ======================================

    def unregister(self):

        if self.registered:

            user32.UnregisterHotKey(
                None,
                HOTKEY_ID
            )

            self.registered = False

            print(
                "[INTEL:HOTKEY] Global shortcut released."
            )


# ==========================================
# APPLICATION ENTRY POINT
# ==========================================

def main():
    # pythonw.exe has no attached console. Do not write private query/audio
    # logs to disk; ordinary python.exe remains available for diagnostics.
    if sys.stdout is None:
        sys.stdout=open(os.devnull,"w",encoding="utf-8")
    if sys.stderr is None:
        sys.stderr=open(os.devnull,"w",encoding="utf-8")

    app=QApplication(sys.argv)
    app.setApplicationName("INTEL")
    app.setStyle("Fusion")
    guard=acquire_instance_guard()
    if guard is None:
        return

    hotkey=None
    try:
        window=IntelWindow()
        hotkey=GlobalHotkey(window)
        app.installNativeEventFilter(hotkey)
        hotkey.register()
        app.aboutToQuit.connect(hotkey.unregister)
        if "--background" in sys.argv:
            window.start_background()
        else:
            window.setWindowOpacity(0.0)
            window.show()
            window.fade_in()
        exit_code=app.exec()
    finally:
        if hotkey is not None:
            hotkey.unregister()
            app.removeNativeEventFilter(hotkey)
        guard.unlock()
    sys.exit(exit_code)


if __name__ == "__main__":

    main()
