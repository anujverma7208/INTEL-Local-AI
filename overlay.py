"""INTEL's original wallpaper-tinted desktop island. No screen sampling."""
import ctypes
import math
import os
import sys
import json
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import (Qt, Signal, QRect, QRectF, QSize, QPoint, QPointF, QTimer,
                            QPropertyAnimation, QEasingCurve, QUrl)
from PySide6.QtGui import (QColor, QPainter, QPen, QBrush, QLinearGradient,
                           QImageReader, QCursor, QDesktopServices)
from PySide6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QTextBrowser,
                               QVBoxLayout, QHBoxLayout, QProgressBar, QApplication)
from html import escape

try:
    import psutil
except ImportError:
    psutil=None


def _mix(a,b,t):
    return QColor(round(a.red()*(1-t)+b.red()*t),
                  round(a.green()*(1-t)+b.green()*t),
                  round(a.blue()*(1-t)+b.blue()*t))


def wallpaper_path():
    """Read wallpaper metadata only; never capture an active desktop/window."""
    if sys.platform!="win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Control Panel\Desktop") as key:
            value=winreg.QueryValueEx(key,"WallPaper")[0]
        path=Path(value)
        if value and path.is_file():
            return path
    except OSError:
        pass
    p=Path(os.environ.get("APPDATA",""))/"Microsoft/Windows/Themes/TranscodedWallpaper"
    return p if p.is_file() else None


def sample_wallpaper(path):
    if path is None:
        # Solid wallpaper color fallback.
        if sys.platform=="win32":
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Control Panel\Colors") as key:
                    rgb=winreg.QueryValueEx(key,"Background")[0]
                r,g,b=map(int,rgb.split())
                return QColor(r,g,b)
            except (OSError,ValueError):
                pass
        return QColor("#4289ab")
    reader=QImageReader(str(path))
    reader.setScaledSize(QSize(32,24))
    image=reader.read()
    if image.isNull():
        return QColor("#4289ab")
    # Focus at top-center of the wallpaper, where the island floats.
    colors=[image.pixelColor(x,y) for y in range(min(8,image.height()))
            for x in range(image.width()//4,max(image.width()//4+1,image.width()*3//4))]
    if not colors:
        return QColor("#4289ab")
    return QColor(*(round(sum(getattr(c,ch)() for c in colors)/len(colors))
                    for ch in ("red","green","blue")))


def tint_palette(color):
    return {"background":_mix(QColor("#080e17"),color,.13).name(),
            "panel":_mix(QColor("#111a29"),color,.19).name(),
            "card":_mix(QColor("#1a2738"),color,.22).name(),
            "border":_mix(QColor("#304052"),color,.28).name(),
            "accent":_mix(QColor("#9aefe9"),color,.23).name()}


def media_key(key):
    if sys.platform=="win32":
        try:
            ctypes.windll.user32.keybd_event(key,0,0,0)
            ctypes.windll.user32.keybd_event(key,0,2,0)
        except (AttributeError,OSError):
            pass


def settings_display():
    if sys.platform=="win32":
        QDesktopServices.openUrl(QUrl("ms-settings:display"))


def _open_public_link(url):
    if url.scheme().lower() in ("https","http") and url.host():
        QDesktopServices.openUrl(url)



def connected_devices():
    """Query locally, off the GUI thread; never mistake paired for connected.
    WinRT connection selectors cover Classic and LE. PnP is a separate
    present-hardware inventory and can include built-in USB devices/displays.
    """
    if sys.platform != "win32":
        return {"bluetooth": [], "hardware": [], "bt_ok": False, "hw_ok": False}
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$bt = @(); $hw = @(); $btOk = $false; $hwOk = $false
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Devices.Enumeration.DeviceInformation,Windows.Devices.Enumeration,ContentType=WindowsRuntime]
    $null = [Windows.Devices.Enumeration.DeviceInformationCollection,Windows.Devices.Enumeration,ContentType=WindowsRuntime]
    $null = [Windows.Devices.Bluetooth.BluetoothDevice,Windows.Devices.Bluetooth,ContentType=WindowsRuntime]
    $null = [Windows.Devices.Bluetooth.BluetoothLEDevice,Windows.Devices.Bluetooth,ContentType=WindowsRuntime]
    $null = [Windows.Devices.Bluetooth.BluetoothConnectionStatus,Windows.Devices.Bluetooth,ContentType=WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $selectors = @(
        [Windows.Devices.Bluetooth.BluetoothDevice]::GetDeviceSelectorFromConnectionStatus([Windows.Devices.Bluetooth.BluetoothConnectionStatus]::Connected),
        [Windows.Devices.Bluetooth.BluetoothLEDevice]::GetDeviceSelectorFromConnectionStatus([Windows.Devices.Bluetooth.BluetoothConnectionStatus]::Connected)
    )
    foreach ($selector in $selectors) {
        $op = [Windows.Devices.Enumeration.DeviceInformation]::FindAllAsync($selector)
        $task = $asTask.MakeGenericMethod([Windows.Devices.Enumeration.DeviceInformationCollection]).Invoke($null,@($op))
        if (-not $task.Wait(3500)) { throw 'Bluetooth query timed out' }
        $bt += @($task.Result | ForEach-Object { $_.Name } | Where-Object { $_ })
    }
    $btOk = $true
} catch {}
try {
    $hw = @(Get-PnpDevice -PresentOnly | Where-Object {
        $_.InstanceId -match '^(USB\\VID_|USBSTOR\\|DISPLAY\\|HID\\VID_)' -and
        $_.FriendlyName -and $_.Class -notin @('USB','System','SoftwareComponent') -and
        $_.FriendlyName -notmatch '^(USB Composite Device|USB Root Hub|Generic USB Hub|HID-compliant (vendor-defined|consumer control|device)|USB Input Device)$'
    } | Select-Object -ExpandProperty FriendlyName)
    $hwOk = $true
} catch {}
[ordered]@{ bluetooth=@($bt | Sort-Object -Unique); hardware=@($hw | Sort-Object -Unique);
            bt_ok=$btOk; hw_ok=$hwOk } | ConvertTo-Json -Compress
"""
    try:
        result = subprocess.run(
            ["powershell.exe","-NoLogo","-NoProfile","-NonInteractive","-Command",script],
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL, timeout=16,
            encoding="utf-8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode == 0:
            data=json.loads(result.stdout.strip())
            if isinstance(data,dict):return data
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return {"bluetooth": [], "hardware": [], "bt_ok": False, "hw_ok": False}


class IslandHeader(QWidget):
    clicked=Signal()
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.angle=0.
        self._press=None
        self._dragging=False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("INTEL island; click to expand")
        self.timer=QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)

    def showEvent(self,event):
        super().showEvent(event)
        self.sync_timer()

    def sync_timer(self):
        if self.isVisible() and self.owner.mode not in ("hidden","floating"):
            if not self.timer.isActive(): self.timer.start()
        else:
            self.timer.stop()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def tick(self):
        self.angle=(self.angle+0.045)%math.tau
        self.update()

    def _global(self,event):
        # Qt6 reports floating-point global positions.
        return event.globalPosition().toPoint() if hasattr(event,"globalPosition") else event.globalPos()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._press=self._global(event)
            self._dragging=False
            self.owner.note_activity()
            self.grabMouse()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            point=self._global(event)
            if not self._dragging and (point-self._press).manhattanLength()>=QApplication.startDragDistance():
                self._dragging=True
                self.owner.begin_drag(point)
            if self._dragging:
                self.owner.drag_to(point)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._press is not None:
            point=self._global(event)
            dragging=self._dragging
            self._press=None
            self._dragging=False
            self.releaseMouse()
            if dragging:
                self.owner.end_drag(point)
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.owner.mode=="hidden":
            p.end()
            return
        accent=QColor(self.owner.palette_data["accent"])
        side=self.owner.mode=="compact" and self.owner.edge in ("left","right")
        if self.owner.mode=="floating":
            # Original full NeuralCore is a child of the header in float mode.
            color=QColor("#71efab" if self.owner.mic_state=="active" else "#4b9d79" if self.owner.mic_state=="standby" else "#7b8592")
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(color)
            p.drawEllipse(QPointF(self.width()-16,16),3.5,3.5)
            p.end()
            return
        y=26. if side else self.height()/2
        cx=self.width()/2 if side else 25.
        p.setPen(QPen(accent,1.5))
        p.setBrush(QColor("#132b38"))
        p.drawEllipse(QPointF(cx,y),13.,13.)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for phase in (0,math.pi/2):
            radius=max(2.,abs(math.cos(self.angle+phase))*12)
            p.setPen(QPen(QColor(accent.red(),accent.green(),accent.blue(),155),.8))
            p.drawEllipse(QRectF(cx-radius,y-12,2*radius,24))
        p.drawEllipse(QRectF(cx-12,y-4,24,8))
        p.setPen(QColor("#e3f6fa"))
        font=p.font();font.setPointSizeF(10.5);font.setBold(True);p.setFont(font)
        if side:
            p.save()
            p.translate(self.width()/2,self.height()/2)
            p.rotate(-90 if self.owner.edge=="left" else 90)
            p.drawText(QRectF(-45,-13,90,26),int(Qt.AlignmentFlag.AlignCenter),"INTEL")
            p.restore()
        else:
            p.drawText(QRectF(46,0,max(60,self.width()-88),self.height()),
                       int(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft),
                       "INTEL" if self.owner.mode=="compact" else "INTEL  /  "+self.owner.short_state())
        state=self.owner.mic_state
        color=QColor("#71efab" if state=="active" else "#4b9d79" if state=="standby" else "#7b8592")
        p.setPen(QPen(color,2.3,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        x=self.width()/2 if side else self.width()-29
        y=self.height()-26 if side else y
        base=(7,14,21,13,6)
        for i,h in enumerate(base):
            if state=="active":
                h=h*(.72+.28*math.sin(self.angle*7+i))
            p.drawLine(QPointF(x+i*4-8,y-h/2),QPointF(x+i*4-8,y+h/2))
        p.end()


class IntelOverlay(QWidget):
    restore_requested=Signal()
    activate_requested=Signal()
    pause_requested=Signal()
    memory_clear_requested=Signal()
    theme_changed=Signal(object)
    stats_requested=Signal()
    devices_ready=Signal(object)

    ORB_SIZE=120
    IDLE_SECONDS=60
    SNAP_DISTANCE=82
    PANEL_WIDTH=480
    PANEL_HEIGHT=480
    COMPACT=QSize(190,52)
    HOVER=QSize(432,494)
    GAP=8

    def __init__(self,neural_core):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|
                            Qt.WindowType.WindowStaysOnTopHint|
                            Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("INTEL desktop island")
        self.hiding=False;self.expanded=False;self.positioned=False
        self.available=False;self._screen_context=False;self._live_state="BOOTING"
        self.mode="compact";self._active=False;self._main_visible=True
        self.edge="top"
        self._screen_name=None
        self._float_center=None
        self._dragging=False
        self._idle_hidden=False
        self._manual_rest=False
        self._last_activity=time.monotonic()
        self._last_devices=0.
        self._device_busy=False
        self._hovered=False;self._pinned=False;self.mic_state="off"
        self.palette_data=tint_palette(QColor("#4289ab"))
        self._wallpaper_key=None
        self.last_stats={}
        self._last_network=None
        self._recent_sources=[]
        self._last_answer="Speak naturally. Say “Hey Intel” to activate."
        self.animation=QPropertyAnimation(self,b"geometry",self)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self._finish_morph)
        self.header=IslandHeader(self)
        self.header.clicked.connect(self.toggle_panel)
        self.orb=self.header # backwards-compatible launcher handle
        self.core=neural_core
        self.core.setMinimumSize(90,90)
        self.core.setFixedSize(100,100)
        self.core.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._build_quick()
        self._build_panel()
        self.devices_ready.connect(self._show_devices)
        self.idle_timer=QTimer(self);self.idle_timer.setInterval(1000)
        self.idle_timer.timeout.connect(self._check_idle)
        self.leave_timer=QTimer(self);self.leave_timer.setSingleShot(True)
        self.leave_timer.timeout.connect(self._check_leave)
        self.telemetry_timer=QTimer(self);self.telemetry_timer.setInterval(1800)
        self.telemetry_timer.timeout.connect(self._telemetry)
        self.wallpaper_timer=QTimer(self);self.wallpaper_timer.setInterval(15000)
        self.wallpaper_timer.timeout.connect(self.refresh_tint)
        self.wallpaper_timer.start()
        self.refresh_tint(force=True)
        self.resize(self.COMPACT)
        self.quick.hide();self.panel.hide()
        self._layout_children()

    def _button(self,label,action,tooltip=""):
        b=QPushButton(label)
        b.setMinimumHeight(30)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:b.setToolTip(tooltip)
        b.clicked.connect(lambda checked=False: (self.note_activity(), action()))
        return b

    def _build_quick(self):
        self.quick=QFrame(self);self.quick.setObjectName("quick")
        l=QVBoxLayout(self.quick);l.setContentsMargins(13,4,13,10);l.setSpacing(7)
        top=QHBoxLayout()
        self.metrics={}
        for name in ("CPU","SYSTEM RAM","BATTERY"):
            frame=QFrame();frame.setObjectName("tile")
            v=QVBoxLayout(frame);v.setContentsMargins(10,7,10,7);v.setSpacing(2)
            label=QLabel(name);label.setObjectName("muted")
            value=QLabel("—");value.setObjectName("metric")
            v.addWidget(label);v.addWidget(value);self.metrics[name]=value
            top.addWidget(frame)
        l.addLayout(top)
        self.app_ram_label=QLabel("INTEL working set · —")
        self.app_ram_label.setObjectName("muted")
        self.app_ram_label.setToolTip("Approximate resident RAM summed over INTEL and its child processes. Shared pages may be counted twice; GPU allocations may not be fully included.")
        l.addWidget(self.app_ram_label)
        self.memory_label=QLabel("Conversation memory · Loading")
        self.memory_label.setObjectName("muted");l.addWidget(self.memory_label)
        self.memory_bar=QProgressBar();self.memory_bar.setTextVisible(False)
        self.memory_bar.setRange(0,1000);self.memory_bar.setFixedHeight(5)
        l.addWidget(self.memory_bar)
        self.context_label=QLabel("Active model context · —")
        self.context_label.setObjectName("muted");l.addWidget(self.context_label)
        self.network_label=QLabel("Network · —");self.network_label.setObjectName("muted")
        l.addWidget(self.network_label)
        row=QHBoxLayout()
        self.clear_button=self._button("Clear history",self.memory_clear_requested.emit,
                                    "Clear saved conversations after confirmation; profile facts are kept.")
        row.addWidget(self.clear_button);row.addWidget(self._button("Open INTEL",self.restore_requested.emit))
        l.addLayout(row)
        media=QHBoxLayout()
        for label,key,tip in (("‹‹",0xB1,"Previous media"),("▶ / Ⅱ",0xB3,"Play / pause media"),
                              ("››",0xB0,"Next media"),("−",0xAE,"Volume down"),
                              ("+",0xAF,"Volume up"),("Mute",0xAD,"Mute or unmute")):
            b=self._button(label,lambda k=key:media_key(k),tip)
            if sys.platform!="win32":b.setEnabled(False)
            media.addWidget(b)
        l.addLayout(media)
        bottom=QHBoxLayout()
        self.activate_button=self._button("Activate voice",self.activate_requested.emit)
        bottom.addWidget(self.activate_button)
        self.pause_button=self._button("Pause mic",self.pause_requested.emit)
        bottom.addWidget(self.pause_button);bottom.addWidget(self._button("Display settings",settings_display))
        l.addLayout(bottom)
        device_row=QHBoxLayout()
        device_title=QLabel("Connected devices");device_title.setObjectName("muted")
        device_row.addWidget(device_title,1)
        device_row.addWidget(self._button("Refresh",lambda:self._request_devices(force=True)))
        device_row.addWidget(self._button("Settings",lambda:QDesktopServices.openUrl(QUrl("ms-settings:bluetooth"))))
        l.addLayout(device_row)
        self.devices=QTextBrowser()
        self.devices.setOpenLinks(False)
        self.devices.setFixedHeight(76)
        self.devices.setPlainText("Device status will load when expanded.")
        l.addWidget(self.devices)

    def _build_panel(self):
        self.panel=QFrame(self);self.panel.setObjectName("active")
        layout=QVBoxLayout(self.panel);layout.setContentsMargins(14,2,14,12);layout.setSpacing(6)
        top=QHBoxLayout()
        self._core_row=top
        top.addWidget(self.core)
        info=QVBoxLayout()
        self.status=QLabel("BOOTING");self.status.setObjectName("metric")
        self.status.setWordWrap(True)
        info.addWidget(self.status)
        sub=QLabel("Voice assistant • local inference");sub.setObjectName("muted")
        info.addWidget(sub)
        info.addStretch()
        top.addLayout(info,1)
        top.addWidget(self._button("Open ↗",self.restore_requested.emit))
        layout.addLayout(top)
        self.answer=QTextBrowser()
        self.answer.setOpenLinks(False);self.answer.setOpenExternalLinks(False)
        self.answer.anchorClicked.connect(_open_public_link)
        self.answer.setPlainText(self._last_answer)
        layout.addWidget(self.answer,1)
        self.active_memory=QLabel("Memory · —")
        self.active_memory.setObjectName("muted");layout.addWidget(self.active_memory)
        row=QHBoxLayout()
        self.active_clear=self._button("Clear history",self.memory_clear_requested.emit)
        row.addWidget(self.active_clear)
        row.addWidget(self._button("Desktop controls",self.show_quick))
        layout.addLayout(row)

    def refresh_tint(self,force=False):
        path=wallpaper_path()
        try:key=(str(path),path.stat().st_mtime_ns if path else sample_wallpaper(None).name())
        except OSError:key=(str(path),0)
        if key==self._wallpaper_key and not force:
            return
        self._wallpaper_key=key
        self.palette_data=tint_palette(sample_wallpaper(path))
        self.apply_theme()
        self.theme_changed.emit(dict(self.palette_data))
        self.update()

    def apply_theme(self):
        c=self.palette_data
        self.setStyleSheet(f"""
            QWidget {{color:#edf5fa;font-family:'Segoe UI';font-size:12px;background:transparent;}}
            QFrame#tile {{background:{c['card']};border:1px solid {c['border']};border-radius:12px;}}
            QLabel#muted {{font-size:11px;color:#aebdca;}}
            QLabel#metric {{font-size:15px;font-weight:600;color:{c['accent']};}}
            QPushButton {{background:{c['card']};color:#edf5fa;border:1px solid {c['border']};
                         border-radius:9px;padding:5px 8px;font-weight:500;}}
            QPushButton:hover {{border:1px solid {c['accent']};background:{c['panel']};}}
            QPushButton:disabled {{color:#657080;}}
            QTextBrowser {{background:{c['background']};border:1px solid {c['border']};
                          border-radius:12px;padding:8px;}}
            QProgressBar {{background:{c['card']};border:none;border-radius:2px;}}
            QProgressBar::chunk {{background:{c['accent']};border-radius:2px;}}
        """)

    def short_state(self):
        return {"WAKE STANDBY":"Standby","MIC PAUSED":"Paused","SEARCHING INTERNET":"Searching",
                "ANALYZING SOURCES":"Research","PREPARING VOICE":"Preparing",
                "AWAITING APPROVAL":"Approval","RESPONSE READY":"Ready"}.get(self._live_state,self._live_state.title())

    def set_activity(self,active,standby,capturing,main_visible):
        was_active=self._active
        self._active=bool(active and not standby)
        if self._active and not was_active:
            self.note_activity(reveal=True)
            self._manual_rest=False
        self.pause_button.setEnabled(bool(active))
        self._main_visible=bool(main_visible)
        self.mic_state=("standby" if standby and capturing else "active" if capturing else "off")
        mic_tip=("Wake-word microphone active" if self.mic_state=="standby" else
                 "Microphone listening" if self.mic_state=="active" else "Microphone not capturing")
        self.header.setToolTip(mic_tip+" · Hover to reveal, drag the header to move")
        self.header.update()
        if self.mode=="hidden":self.update()
        if was_active and not self._active:
            self._pinned=False
        self._choose_mode()

    def note_activity(self,reveal=False):
        self._last_activity=time.monotonic()
        if reveal:
            self._idle_hidden=False

    def _rest_mode(self):
        return "floating" if self.edge is None else "compact"

    def _working(self):
        return self._live_state in {"BOOTING","PROCESSING","READING","TRANSCRIBING",
            "SEARCHING INTERNET","ANALYZING SOURCES","PREPARING VOICE","RESPONDING",
            "AWAITING APPROVAL"}

    def _check_idle(self):
        if self.hiding or not self.isVisible() or self._dragging or self._working() or self._hovered:
            return
        if time.monotonic()-self._last_activity>=self.IDLE_SECONDS and not self._idle_hidden:
            self._idle_hidden=True;self._pinned=False;self._manual_rest=True
            self._set_mode("hidden")

    def _choose_mode(self):
        if self.hiding or self._dragging or not self.isVisible():
            return
        if self._idle_hidden:
            target="hidden"
        elif self._pinned or (self._active and not self._main_visible and not self._manual_rest):
            target="active"
        elif self._hovered and self.edge is not None:
            target="hover"
        else:
            target=self._rest_mode()
        self._set_mode(target)

    def show_quick(self):
        self.note_activity(reveal=True)
        self._pinned=False;self._manual_rest=True
        self._hovered=True
        self._set_mode("hover")

    def toggle_panel(self):
        self.note_activity(reveal=True)
        if self.mode=="active":
            self._pinned=False;self._manual_rest=True
            self._set_mode("hover" if self._hovered and self.edge is not None else self._rest_mode())
        else:
            self._pinned=True;self._manual_rest=False
            self._set_mode("active")

    def enterEvent(self,event):
        super().enterEvent(event)
        if self._dragging or self.hiding:
            return
        self.note_activity(reveal=True)
        self.leave_timer.stop();self._hovered=True
        self._choose_mode()

    def leaveEvent(self,event):
        super().leaveEvent(event)
        if not self._dragging:
            self.leave_timer.start(230)

    def _check_leave(self):
        if self._dragging or self.geometry().contains(QCursor.pos()):
            return
        self._hovered=False
        self.note_activity()
        self._choose_mode()

    def _screen_at(self,point):
        return QApplication.screenAt(point) or self.screen() or QApplication.primaryScreen()

    def available_geometry(self):
        screen=next((x for x in QApplication.screens() if x.name()==self._screen_name),None)
        screen=screen or self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0,0,1200,780)

    @staticmethod
    def _clamp(center,size,area):
        x=max(area.left(),min(center.x()-size.width()//2,area.right()-size.width()+1))
        y=max(area.top(),min(center.y()-size.height()//2,area.bottom()-size.height()+1))
        return QRect(x,y,size.width(),size.height())

    def target_geometry(self,expanded=None):
        area=self.available_geometry()
        mode=self.mode if expanded is None else ("active" if expanded else self._rest_mode())
        if mode=="hidden":
            size=QSize(96,6) if self.edge in ("top","bottom") else QSize(6,96) if self.edge else QSize(16,16)
        elif mode=="floating":
            size=QSize(self.ORB_SIZE,self.ORB_SIZE)
        elif mode=="compact":
            size=QSize(52,174) if self.edge in ("left","right") else self.COMPACT
        elif mode=="hover":
            size=self.HOVER
        else:
            size=QSize(self.PANEL_WIDTH,self.PANEL_HEIGHT+60)
        w=min(size.width(),area.width());h=min(size.height(),area.height())
        size=QSize(w,h)
        if self.edge is None:
            return self._clamp(self._float_center or area.center(),size,area)
        gap=0  # dock and reveal strip share the exact work-area edge
        if self.edge=="top":return QRect(area.center().x()-w//2,area.top()+gap,w,h)
        if self.edge=="bottom":return QRect(area.center().x()-w//2,area.bottom()-h-gap+1,w,h)
        if self.edge=="left":return QRect(area.left()+gap,area.center().y()-h//2,w,h)
        return QRect(area.right()-w-gap+1,area.center().y()-h//2,w,h)

    def begin_drag(self,point):
        self.note_activity(reveal=True)
        self.animation.stop();self.leave_timer.stop();self.telemetry_timer.stop()
        self._dragging=True;self._pinned=False;self._hovered=False
        self._manual_rest=True;self.edge=None
        self.mode="floating";self.expanded=False
        self.quick.hide();self.panel.hide()
        self.drag_to(point)
        self._finish_morph()

    def drag_to(self,point):
        if not self._dragging:return
        screen=self._screen_at(point)
        if screen:self._screen_name=screen.name()
        area=self.available_geometry()
        self._float_center=QPoint(point)
        self.setGeometry(self._clamp(point,QSize(self.ORB_SIZE,self.ORB_SIZE),area))
        self._layout_children()

    def end_drag(self,point):
        if not self._dragging:return
        self._dragging=False;self.note_activity()
        screen=self._screen_at(point)
        if screen:self._screen_name=screen.name()
        area=self.available_geometry()
        distances={"left":abs(point.x()-area.left()),"right":abs(area.right()-point.x()),
                   "top":abs(point.y()-area.top()),"bottom":abs(area.bottom()-point.y())}
        closest=min(distances,key=distances.get)
        self.edge=closest if distances[closest]<=self.SNAP_DISTANCE else None
        self._float_center=QPoint(point)
        self._hovered=False;self._pinned=False;self._manual_rest=True
        self._set_mode(self._rest_mode(),force=True)

    def _place_core(self):
        if self.mode=="floating":
            if self.core.parentWidget() is not self.header:
                self._core_row.removeWidget(self.core)
                self.core.setParent(self.header)
            self.core.move((self.header.width()-self.core.width())//2,
                           (self.header.height()-self.core.height())//2)
            self.core.show()
        elif self.core.parentWidget() is self.header:
            self.core.hide()
            self.core.setParent(self.panel)
            self._core_row.insertWidget(0,self.core)
            self.core.show()

    def _set_mode(self,mode,force=False):
        previous=self.mode
        target_mode_changed=mode!=previous
        self.mode=mode
        self.expanded=mode in ("hover","active")
        target=self.target_geometry()
        if not self.isVisible():
            self.setGeometry(target)
            self._finish_morph()
            return
        if not force and not target_mode_changed and (self.animation.state()==QPropertyAnimation.State.Running or self.geometry()==target):
            return
        self.animation.stop();self.telemetry_timer.stop()
        self.quick.hide();self.panel.hide()
        self._place_core()
        self.header.sync_timer()
        self.animation.setDuration(255 if force else 210 if self.expanded else 175)
        self.animation.setStartValue(self.geometry());self.animation.setEndValue(target)
        self.animation.start()

    def _finish_morph(self):
        self._layout_children()
        self._place_core()
        self.quick.setVisible(self.mode=="hover")
        self.panel.setVisible(self.mode=="active")
        self.header.sync_timer()
        if self.mode=="hover" and self.isVisible():
            self._telemetry();self.telemetry_timer.start();self.stats_requested.emit()
            self._request_devices()
        elif self.mode=="active" and self.isVisible():
            self.stats_requested.emit()
        else:
            self.telemetry_timer.stop()
        self.update()

    def _layout_children(self):
        header_height=self.height() if self.mode in ("floating","hidden","compact") else 52
        self.header.setGeometry(0,0,self.width(),header_height)
        self.quick.setGeometry(0,52,self.width(),max(0,self.height()-52))
        self.panel.setGeometry(0,52,self.width(),max(0,self.height()-52))
        if self.mode=="floating" and self.core.parentWidget() is self.header:
            self.core.move((self.header.width()-self.core.width())//2,
                           (self.header.height()-self.core.height())//2)

    def resizeEvent(self,event):
        super().resizeEvent(event);self._layout_children()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect()).adjusted(1,1,-1,-1)
        if self.mode=="hidden":
            c=QColor("#71efab" if self.mic_state=="active" else "#4b9d79" if self.mic_state=="standby" else "#9aa3b1")
            c.setAlpha(165)
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(c)
            p.drawRoundedRect(rect,3,3);p.end();return
        c=QColor(self.palette_data["panel"]);c.setAlpha(231)
        d=QColor(self.palette_data["background"]);d.setAlpha(241)
        grad=QLinearGradient(rect.topLeft(),rect.bottomRight())
        grad.setColorAt(0,c);grad.setColorAt(1,d)
        p.setBrush(QBrush(grad))
        border=QColor(self.palette_data["border"]);border.setAlpha(210)
        p.setPen(QPen(border,1.1))
        radius=min(rect.width()/2,rect.height()/2) if self.mode=="floating" else 23
        p.drawRoundedRect(rect,radius,radius)
        p.end()

    def present(self):
        self.hiding=False
        self.setWindowOpacity(1.0)
        if not self.isVisible():
            self._idle_hidden=False;self.note_activity()
            self.mode=self._rest_mode();self.expanded=False
            self.setGeometry(self.target_geometry())
            self.show()
        self.idle_timer.start()
        self._choose_mode()
        if self.animation.state()!=QPropertyAnimation.State.Running:
            self._finish_morph()

    def hideEvent(self,event):
        super().hideEvent(event)
        self.telemetry_timer.stop()
        self.idle_timer.stop()

    def dismiss(self):
        # Used for genuine exit or temporary screen capture.
        self.animation.stop();self.telemetry_timer.stop();self.idle_timer.stop()
        self._pinned=False;self._hovered=False;self.hiding=True
        self._idle_hidden=False;self._manual_rest=False
        self.mode=self._rest_mode();self.expanded=False
        self.hide();self.quick.hide();self.panel.hide()

    def set_state(self,state):
        prev=self._live_state
        self._live_state=state;self.status.setText(state);self.core.set_state(state)
        if state!=prev and (self._working() or state=="RESPONSE READY"):
            self.note_activity(reveal=True);self._manual_rest=False
            self._choose_mode()
        self.header.update()

    def set_screen_context(self,enabled):
        self._screen_context=bool(enabled)

    def set_available(self,enabled):
        self.available=bool(enabled)
        self.clear_button.setEnabled(self.available)
        self.active_clear.setEnabled(self.available)

    def _telemetry(self):
        if not psutil:
            self.metrics["CPU"].setText("Unavailable")
            self.metrics["SYSTEM RAM"].setText("Unavailable")
            self.metrics["BATTERY"].setText("—")
            self.app_ram_label.setText("INTEL working set · install psutil")
            return
        try:
            self.metrics["CPU"].setText(f"{psutil.cpu_percent(interval=None):.0f}%")
            vm=psutil.virtual_memory()
            self.metrics["SYSTEM RAM"].setText(f"{vm.percent:.0f}%")
            self.metrics["SYSTEM RAM"].setToolTip(f"Total system memory: {(vm.total-vm.available)/2**30:.1f} / {vm.total/2**30:.1f} GiB used (all apps)")
            process=psutil.Process(os.getpid())
            rss=0
            for child in [process]+process.children(recursive=True):
                try: rss+=child.memory_info().rss
                except (psutil.NoSuchProcess,psutil.AccessDenied):pass
            self.app_ram_label.setText(f"INTEL working set ≈ {rss/2**30:.2f} GiB · system {(vm.total-vm.available)/2**30:.1f}/{vm.total/2**30:.1f} GiB")
            battery=psutil.sensors_battery()
            self.metrics["BATTERY"].setText(f"{battery.percent:.0f}%" if battery else "AC")
            net=psutil.net_io_counters();now=time.monotonic()
            if self._last_network and now>self._last_network[0]:
                elapsed=now-self._last_network[0]
                down=max(0,net.bytes_recv-self._last_network[1])/elapsed/1024
                up=max(0,net.bytes_sent-self._last_network[2])/elapsed/1024
                self.network_label.setText(f"Network · ↓ {down:.0f} KB/s  ↑ {up:.0f} KB/s")
            self._last_network=(now,net.bytes_recv,net.bytes_sent)
        except Exception:
            pass
        self._request_devices()

    def _request_devices(self,force=False):
        if self._device_busy or self.mode!="hover":
            return
        if not force and self._last_devices and time.monotonic()-self._last_devices<40:
            return
        self._device_busy=True
        if not self._last_devices:self.devices.setPlainText("Checking connected devices…")
        def work():
            data=connected_devices()
            try:self.devices_ready.emit(data)
            except RuntimeError:pass
        threading.Thread(target=work,daemon=True,name="INTEL-device-status").start()

    def _show_devices(self,data):
        self._device_busy=False;self._last_devices=time.monotonic()
        def names(key,ok_key,empty):
            values=data.get(key) or []
            if isinstance(values,str):values=[values]
            result=", ".join(escape(str(v)) for v in values)
            if not data.get(ok_key):
                return (result+" · partial results") if result else "Unavailable"
            return result or empty
        bt=names("bluetooth","bt_ok","No connected devices reported")
        hw=names("hardware","hw_ok","No matching devices reported")
        self.devices.setHtml(f"<b>Bluetooth connected</b> · {bt}<br><b>Present USB / display / HID</b> · {hw}")
        self.devices.setToolTip("Bluetooth uses Windows connection status; present hardware can include built-in devices. Refresh for a new reading.")

    def set_memory_stats(self,data):
        self.last_stats=dict(data or {})
        count=int(data.get("turns",0));limit=max(1,int(data.get("max_turns",1)))
        kb=float(data.get("bytes",0))/1024
        enabled="ON" if data.get("enabled") else "OFF"
        self.memory_label.setText(f"Memory {enabled} · {count:,} / {limit:,} turns · {kb/1024:.1f} MB")
        self.active_memory.setText(self.memory_label.text())
        self.memory_bar.setValue(min(1000,round(count/limit*1000)))
        ctx=data.get("context") or {}
        tokens=ctx.get("prompt_tokens");capacity=ctx.get("capacity")
        prompt=f"Context · {tokens:,}/{capacity:,}" if isinstance(tokens,int) and isinstance(capacity,int) else "Context · —"
        models=data.get("resident_models")
        if isinstance(models,list):
            loaded=" + ".join({"fast":"1.7B","deep":"4B"}.get(m,str(m)) for m in models) or "None"
            prompt+=f"  ·  Loaded {loaded}"
        self.context_label.setText(prompt)
        self.context_label.setToolTip("Last prompt tokens / context capacity; currently resident language models.")

    def show_answer(self,answer,elapsed,sources=None):
        self._last_answer=str(answer)
        sources=list(sources or [])
        visible=self._last_answer.split("\n\nSOURCES",1)[0] if sources else self._last_answer
        body=escape(visible).replace("\n","<br>")
        if sources:
            body+="<hr><b>Research sources</b><br>"
            for i,card in enumerate(sources,1):
                url=str(card.get("url",""))
                if not url.startswith(("https://","http://")):
                    continue
                body+=f'<p><a style="color:#8be4eb" href="{escape(url,quote=True)}">[{i}] {escape(str(card.get("title","Source")))}</a><br><small>{escape(str(card.get("status","")))}</small></p>'
            body+="<small>Preview images are in the main transcript.</small>"
        self.answer.setHtml(body+f"<p style='color:#aebdca;font-size:11px'>Response: {elapsed:.2f}s</p>")

    def show_error(self,error):
        self.answer.setPlainText("ERROR\n\n"+str(error))
