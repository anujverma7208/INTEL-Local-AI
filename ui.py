"""INTEL — voice-only resident desktop assistant.

Replace ui.py, overlay.py and launch_intel.py together. Keep the latest
core/agent.py, core/brain.py, tools/internet.py and config.py.
Ordinary launch starts continuous voice conversation after initialization.
Launch with --background to wait for "Hey Intel" in the visible system tray.
"Shutdown"/"go to sleep" returns to wake standby. "Stop listening" fully
pauses capture; Resume Voice must be explicitly selected. "Exit Intel" quits.
No keyboard command entry. Read-only conversation transcript is retained
for accessibility, mathematics, sources and long responses.
Local Whisper, VAD, speech, dual model and web progress are unchanged.
Recognized action requests and file changes retain explicit visual approval.
No audio is saved; wake detection is local and not speaker identification.
"""
import sys
import math
import time
import re
import threading
import queue
from collections import deque, OrderedDict
import os
import importlib.util
import hashlib
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    Qt,
    QTimer,
    QObject,
    QThread,
    Signal,
    Slot,
    QRectF,
    QSize,
    QPointF,
    QEvent,
    QByteArray,
    QBuffer,
    QIODevice,
    QPropertyAnimation,
    QEasingCurve,
    QLockFile
)

from PySide6.QtGui import (
    QPainter,
    QColor,
    QPen,
    QBrush,
    QRadialGradient,
    QLinearGradient,
    QPainterPath,
    QFont,
    QIcon,
    QPixmap
)

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFrame,
    QSizePolicy,
    QMessageBox,
    QFileDialog,
    QDialog,
    QPlainTextEdit,
    QDialogButtonBox,
    QSystemTrayIcon,
    QMenu
)

from core.agent import Intel
from math_chat import MathChat
from overlay import IntelOverlay
from research_mode import ResearchDialog
from core.deep_research import ResearchEngine, ResearchCancelled, ResearchError
from tools.screen_reader import ScreenReader
from tools.workspace_editor import plan_edit, apply_approved_edit, validate_path


# ==========================================
# INTEL ANIMATED NEURAL CORE
# ==========================================

class NeuralCore(QWidget):
    """An original, depth-shaded Earth globe with one audio waveform ring."""

    COLORS = {
        "BOOTING": "#7ce6ed", "ONLINE": "#58dfe6",
        "LISTENING": "#72ffc7", "WAKE STANDBY": "#9cbfff", "TRANSCRIBING": "#7ac9ff",
        "PROCESSING": "#b29aff", "READING": "#9eeed9",
        "MIC PAUSED": "#94a3b8", "AWAITING APPROVAL": "#fbbf24",
        "SEARCHING INTERNET": "#8abaff", "ANALYZING SOURCES": "#b29aff",
        "PREPARING VOICE": "#7edcff", "RESPONDING": "#63e8ff",
        "RESPONSE READY": "#a3f9f2", "ERROR": "#ffb46c",
        "SHUTTING DOWN": "#66849f",
    }

    # Deliberately simplified continent silhouettes for the indicator, not
    # geographic reference data. Coordinates are longitude, latitude.
    LAND = (
        ((-168,65),(-150,71),(-130,70),(-105,75),(-83,72),(-65,60),
         (-52,50),(-64,45),(-78,29),(-82,25),(-96,20),(-100,16),
         (-83,9),(-78,8),(-83,18),(-99,24),(-116,32),(-126,48),
         (-142,59),(-165,55)),
        ((-82,11),(-65,12),(-50,4),(-35,-6),(-40,-22),(-53,-32),
         (-58,-42),(-67,-55),(-72,-44),(-75,-21),(-81,-7)),
        ((-73,60),(-59,80),(-28,82),(-20,72),(-46,60)),
        ((-10,36),(-9,44),(-1,49),(9,53),(19,58),(23,70),(38,68),
         (48,71),(63,68),(85,74),(113,72),(139,69),(163,65),
         (176,59),(153,52),(142,46),(135,34),(121,23),(106,8),
         (100,3),(96,20),(84,22),(80,8),(72,20),(67,25),
         (57,26),(49,12),(42,14),(38,29),(30,36),(17,39),(5,43)),
        ((-17,34),(0,37),(21,33),(33,30),(42,14),(52,11),(41,-8),
         (34,-22),(27,-34),(13,-35),(5,-20),(-5,-2),(-17,13)),
        ((112,-13),(132,-11),(143,-17),(153,-27),(146,-39),
         (132,-35),(116,-32),(112,-23)),
        ((46,-13),(51,-16),(49,-26),(44,-23)),
        ((130,32),(141,45),(147,42),(136,32)),
        ((96,6),(107,1),(114,-7),(133,-5),(141,-9),(122,-11),(104,-4)),
        ((166,-35),(179,-38),(174,-46),(166,-47)),
        ((-180,-66),(-120,-71),(-60,-67),(0,-70),(60,-68),
         (120,-72),(180,-66),(180,-89),(-180,-89)),
    )
    _land_cache = None
    _grid_cache = None

    def __init__(self):
        super().__init__()
        self.setMinimumSize(165, 165)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("INTEL globe and live audio waveform")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.state = "BOOTING"
        self.color = QColor(self.COLORS[self.state])
        self.longitude = 30.0
        self.phase = 0.0
        self.audio_target = self.audio_level = 0.0
        self.audio_updated = 0.0
        self.spectrum = [0.0] * 24
        self.target_spectrum = [0.0] * 24
        self.last_frame = time.perf_counter()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.animate)
        if NeuralCore._land_cache is None:
            NeuralCore._land_cache = self._build_land()
        if NeuralCore._grid_cache is None:
            NeuralCore._grid_cache = [
                [self._xyz(math.radians(lat),math.radians(lon)) for lon in range(-180,181,6)]
                for lat in range(-60,61,20)
            ] + [
                [self._xyz(math.radians(lat),math.radians(lon)) for lat in range(-90,91,6)]
                for lon in range(-180,180,30)
            ]

    @staticmethod
    def _inside(x, y, polygon):
        inside = False
        j = len(polygon) - 1
        for i, (xi, yi) in enumerate(polygon):
            xj, yj = polygon[j]
            if (yi > y) != (yj > y):
                if x < (xj-xi)*(y-yi)/(yj-yi)+xi:
                    inside = not inside
            j = i
        return inside

    @classmethod
    def _build_land(cls):
        points = []
        for latitude in range(-84, 85, 3):
            step = max(3, round(3 / max(.25, math.cos(math.radians(latitude)))))
            for longitude in range(-179, 180, step):
                if any(cls._inside(longitude, latitude, p) for p in cls.LAND):
                    lat = math.radians(latitude)
                    lon = math.radians(longitude)
                    points.append((math.cos(lat)*math.sin(lon),
                                   math.sin(lat),
                                   math.cos(lat)*math.cos(lon)))
        return points

    def sizeHint(self):
        return QSize(270, 270)

    def set_state(self, state):
        self.state = state if state in self.COLORS else "ONLINE"
        self.update()

    def set_audio_level(self, level, spectrum=None):
        self.audio_target = max(0.0, min(1.0, float(level)))
        if spectrum is not None:
            values = list(spectrum)[:24]
            self.target_spectrum = [max(0., min(1., float(v))) for v in values]
            self.target_spectrum += [0.] * (24-len(self.target_spectrum))
        self.audio_updated = time.perf_counter()

    def showEvent(self, event):
        super().showEvent(event)
        self.last_frame = time.perf_counter()
        if not self.timer.isActive():
            self.timer.start(33)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    @staticmethod
    def _c(color, alpha=255):
        c = QColor(color)
        c.setAlpha(max(0, min(255, int(alpha))))
        return c

    def animate(self):
        if not self.isVisible():
            self.timer.stop()
            return
        now = time.perf_counter()
        dt = min(.06, max(0., now-self.last_frame))
        self.last_frame = now
        if now-self.audio_updated > .20:
            self.audio_target = 0.
            self.target_spectrum = [0.]*24
        smooth = 1-math.exp(-12*dt)
        self.audio_level += (self.audio_target-self.audio_level)*smooth
        self.spectrum = [a+(b-a)*smooth for a,b in zip(self.spectrum,self.target_spectrum)]
        target = QColor(self.COLORS[self.state])
        mix = 1-math.exp(-5*dt)
        self.color = QColor.fromRgbF(
            self.color.redF()+(target.redF()-self.color.redF())*mix,
            self.color.greenF()+(target.greenF()-self.color.greenF())*mix,
            self.color.blueF()+(target.blueF()-self.color.blueF())*mix)
        self.longitude = (self.longitude + dt*9) % 360
        self.phase += dt*2.2
        self.update()

    def _project(self, xyz, turn, tilt, radius):
        x,y,z = xyz
        c,s = self._turn_cs
        x,z = x*c-z*s,x*s+z*c
        c,s = self._tilt_cs
        y,z = y*c-z*s,y*s+z*c
        return x*radius,-y*radius,z

    @staticmethod
    def _xyz(lat, lon):
        return math.cos(lat)*math.sin(lon), math.sin(lat), math.cos(lat)*math.cos(lon)

    def _gridline(self, painter, points, turn, tilt, radius):
        path = QPainterPath()
        active = False
        for point in points:
            x,y,z = self._project(point,turn,tilt,radius)
            if z >= 0:
                if not active: path.moveTo(x,y)
                else: path.lineTo(x,y)
                active = True
            else:
                active = False
        painter.drawPath(path)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        side=min(self.width(),self.height())
        if side <= 0:
            painter.end()
            return
        painter.translate(self.width()/2,self.height()/2)
        painter.scale(side/240.,side/240.)
        radius=76.
        ring_radius=94.
        color=self.color
        level=self.audio_level
        # Single globe, projected orthographically and lit from upper left.
        atmosphere=QRadialGradient(QPointF(0,0),88)
        atmosphere.setColorAt(0,self._c(color,0))
        atmosphere.setColorAt(.81,self._c(color,0))
        atmosphere.setColorAt(.87,self._c(color,75))
        atmosphere.setColorAt(1,self._c(color,0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(atmosphere))
        painter.drawEllipse(QPointF(0,0),88,88)
        globe=QPainterPath()
        globe.addEllipse(QPointF(0,0),radius,radius)
        painter.save()
        painter.setClipPath(globe)
        ocean=QRadialGradient(QPointF(-27,-29),142)
        ocean.setColorAt(0,QColor("#174553"))
        ocean.setColorAt(.45,QColor("#0c2439"))
        ocean.setColorAt(1,QColor("#020611"))
        painter.fillPath(globe,QBrush(ocean))
        turn=math.radians(self.longitude)
        tilt=math.radians(-14)
        self._turn_cs=(math.cos(turn),math.sin(turn))
        self._tilt_cs=(math.cos(tilt),math.sin(tilt))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._c(color,45),.55))
        for points in self._grid_cache:
            self._gridline(painter,points,turn,tilt,radius)
        painter.setPen(Qt.PenStyle.NoPen)
        compact=side<150
        for i,point in enumerate(self._land_cache):
            if compact and i%3: continue
            x,y,z=self._project(point,turn,tilt,radius)
            if z<=0: continue
            brightness=.25+.75*z
            painter.setBrush(QBrush(self._c(color,60+165*brightness)))
            dot=(.87 if compact else 1.00)*(.63+.46*z)
            painter.drawEllipse(QPointF(x,y),dot,dot)
        shine=QRadialGradient(QPointF(-42,-45),74)
        shine.setColorAt(0,self._c(QColor("#e0fbff"),55))
        shine.setColorAt(.65,self._c(color,9))
        shine.setColorAt(1,self._c(color,0))
        painter.setBrush(QBrush(shine))
        painter.drawEllipse(QPointF(-25,-27),74,74)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._c(color,160),.9))
        painter.drawPath(globe)
        # A single circular waveform. Its geometry comes from actual measured
        # microphone/output levels, not a pre-scripted speech animation.
        waveform=QPainterPath()
        for i in range(193):
            a=math.tau*i/192
            index=(i/192)*24
            j=int(index)%24
            f=index-int(index)
            band=self.spectrum[j]*(1-f)+self.spectrum[(j+1)%24]*f
            ripple=(.25+.75*band)*math.sin(a*12+self.phase)
            radius_delta=level*(3.5+12*ripple+5*math.sin(a*5-self.phase*.65))
            r=ring_radius+radius_delta
            x,y=math.cos(a)*r,math.sin(a)*r
            if i==0: waveform.moveTo(x,y)
            else: waveform.lineTo(x,y)
        waveform.closeSubpath()
        if level>.015:
            for width, alpha in [(8,25),(4,48)]:
                painter.setPen(QPen(self._c(color,alpha*level),width))
                painter.drawPath(waveform)
        painter.setPen(QPen(self._c(color,130+125*level),1.6+1.2*level))
        painter.drawPath(waveform)
        painter.end()


# ------------------------------------------
# Voice setup / local processing
# ------------------------------------------
VOICE_ROOT = Path(__file__).resolve().parent / "models" / "intel_voice"
VOICE_REL = Path("en/en_US/ryan/high/en_US-ryan-high.onnx")
VOICE_MODEL = VOICE_ROOT / VOICE_REL
STT_MODEL = VOICE_ROOT / "whisper-base.en"
FAST_STT_MODEL = VOICE_ROOT / "whisper-tiny.en"

def setup_whisper():
    """Install only recognition dependencies; no speech synthesis changes."""
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "sounddevice", "faster-whisper", "numpy",
                           "huggingface-hub", "webrtcvad-wheels"])
    subprocess.check_call([sys.executable, str(Path(__file__).resolve()),
                           "--download-whisper"])
    return 0

def download_whisper():
    from huggingface_hub import snapshot_download
    snapshot_download(repo_id="Systran/faster-whisper-base.en",
        local_dir=str(STT_MODEL), allow_patterns=["config.json", "model.bin",
        "tokenizer.json", "vocabulary.txt", "preprocessor_config.json"])
    print("Whisper base.en installed locally. Launch INTEL normally.")
    return 0

def setup_fast_listening():
    from huggingface_hub import snapshot_download
    snapshot_download(repo_id="Systran/faster-whisper-tiny.en",
        local_dir=str(FAST_STT_MODEL), allow_patterns=["config.json","model.bin",
        "tokenizer.json","vocabulary.txt","preprocessor_config.json"])
    print("Fast listening model installed. Restart INTEL; the base model remains available.")
    return 0

def stt_assets_ready(path):
    return all((path/name).is_file() for name in
               ("model.bin","config.json","tokenizer.json","vocabulary.txt"))

NATURAL_ROOT = VOICE_ROOT / "kokoro"
NATURAL_MODEL = NATURAL_ROOT / "kokoro-v1.0.int8.onnx"
NATURAL_VOICES = NATURAL_ROOT / "voices-v1.0.bin"
# Original Kokoro female voice, suggested in the previous voice upgrade.
# Optional config.py override: NATURAL_VOICE = "am_michael"
import config as _intel_config
NATURAL_VOICE = getattr(_intel_config, "NATURAL_VOICE", "af_heart")

def setup_natural_voice():
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "kokoro-onnx>=0.5,<0.7", "sounddevice"])
    subprocess.check_call([sys.executable, str(Path(__file__).resolve()),
                           "--download-natural-voice"])
    return 0

def download_natural_voice():
    from urllib.request import urlopen
    import shutil
    base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
    NATURAL_ROOT.mkdir(parents=True, exist_ok=True)
    for target in (NATURAL_MODEL, NATURAL_VOICES):
        if target.is_file() and target.stat().st_size > 1024:
            continue
        part = target.with_suffix(target.suffix + ".part")
        print("Downloading", target.name, flush=True)
        try:
            with urlopen(base + target.name, timeout=90) as response, part.open("wb") as out:
                expected = response.headers.get("Content-Length")
                shutil.copyfileobj(response, out, length=1024*1024)
            if expected and part.stat().st_size != int(expected):
                raise IOError("Incomplete model download")
            if part.stat().st_size < 1024:
                raise IOError("Invalid model download")
            part.replace(target)
        finally:
            if part.is_file():
                part.unlink()
    print("Natural voice installed. Launch INTEL normally.")
    return 0

def setup_voice():
    """Explicit one-time install/download. No audio or text is uploaded."""
    import subprocess
    print("Installing offline INTEL voice dependencies in this Python environment...")
    subprocess.check_call([
        sys.executable, "-m", "pip", "install", "piper-tts>=1.3",
        "sounddevice", "faster-whisper", "numpy", "huggingface-hub"
    ])
    subprocess.check_call([sys.executable, str(Path(__file__).resolve()), "--download-voice-assets"])
    return 0

def download_voice_assets():
    from huggingface_hub import hf_hub_download, snapshot_download
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    for name in (str(VOICE_REL).replace("\\", "/"),
                 str(VOICE_REL).replace("\\", "/")+".json"):
        hf_hub_download(repo_id="rhasspy/piper-voices", filename=name,
                        local_dir=str(VOICE_ROOT))
    snapshot_download(repo_id="Systran/faster-whisper-base.en",
                      local_dir=str(STT_MODEL),
                      allow_patterns=["config.json", "model.bin",
                                      "tokenizer.json", "vocabulary.txt",
                                      "preprocessor_config.json"])
    print("Voice assets installed. Run python launch_intel.py to start INTEL.")
    return 0


class IntelVoice(QObject):
    """Local half-duplex voice; capture only in explicitly selected Voice Mode."""
    level = Signal(float, object)
    phase = Signal(str)
    transcript = Signal(str)
    finished = Signal()
    error = Signal(str)
    idle_timeout = Signal()
    mic_activity = Signal(str)

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._mode = ""
        self._stop = threading.Event()
        self._finish_capture = threading.Event()
        self._shutdown = threading.Event()
        self._voice = None
        self._whisper = None
        self._voice_primed = False
        self.thinking_cues=bool(getattr(_intel_config,"THINKING_EFFECTS",True))
        self._whisper_primed = False
        self._audio_cache = OrderedDict()
        self.last_stt_seconds = None
        self.first_pcm_at = None
        self._voice_lock = threading.Lock()
        self._synthesis_lock = threading.Lock()
        self._voice_preference = "fast" if getattr(_intel_config,"VOICE_ENGINE","kokoro")=="piper" else "natural"
        self._whisper_lock = threading.Lock()
        self._thread = None
        self._warm_thread = None
        self._natural_failed = False
        self._stream_text_queue = None

    @staticmethod
    def _has_module(name):
        try:
            return importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            return False

    @classmethod
    def natural_ready(cls):
        return (NATURAL_MODEL.is_file() and NATURAL_VOICES.is_file()
                and cls._has_module("kokoro_onnx"))

    @classmethod
    def piper_ready(cls):
        return (VOICE_MODEL.is_file()
                and Path(str(VOICE_MODEL)+".json").is_file()
                and cls._has_module("sounddevice")
                and cls._has_module("numpy")
                and (cls._has_module("piper_tts") or cls._has_module("piper")))

    @classmethod
    def speech_ready(cls):
        return (cls._has_module("sounddevice") and cls._has_module("numpy")
                and (cls.natural_ready() or cls.piper_ready()))

    def _get_whisper(self):
        with self._whisper_lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel
                preferred = (FAST_STT_MODEL if str(getattr(_intel_config, "WHISPER_MODEL", "base.en")).lower() == "tiny.en"
                             else STT_MODEL)
                alternate = STT_MODEL if preferred == FAST_STT_MODEL else FAST_STT_MODEL
                path = preferred if stt_assets_ready(preferred) else alternate
                try:
                    self._whisper = WhisperModel(str(path), device="cpu",
                        compute_type="int8", cpu_threads=4, local_files_only=True)
                except Exception:
                    fallback = STT_MODEL if path == FAST_STT_MODEL else FAST_STT_MODEL
                    if not stt_assets_ready(fallback):
                        raise
                    path=fallback
                    self._whisper = WhisperModel(str(path), device="cpu",
                        compute_type="int8", cpu_threads=4, local_files_only=True)
                print("[INTEL:VOICE] Speech recognizer loaded:", path.name)
            return self._whisper

    def _get_voice(self):
        with self._voice_lock:
            if self._voice is None:
                if self._voice_preference=="natural" and self.natural_ready() and not self._natural_failed:
                    try:
                        from kokoro_onnx import Kokoro
                        try:
                            import onnxruntime as ort
                            opts=ort.SessionOptions()
                            opts.intra_op_num_threads=max(1,min(8,int(getattr(
                                _intel_config,"TTS_THREADS",min(4,os.cpu_count() or 4)))))
                            opts.inter_op_num_threads=1
                            session=ort.InferenceSession(str(NATURAL_MODEL),
                                sess_options=opts,providers=["CPUExecutionProvider"])
                            self._voice=("kokoro",Kokoro.from_session(session,str(NATURAL_VOICES)))
                            print("[INTEL:VOICE] Kokoro CPU threads:",opts.intra_op_num_threads)
                        except Exception as exc:
                            print("[INTEL:VOICE] Tuned session unavailable; using default:",exc)
                            self._voice=("kokoro",Kokoro(str(NATURAL_MODEL),str(NATURAL_VOICES)))
                    except Exception as exc:
                        self._natural_failed = True
                        print("[INTEL:VOICE] Natural voice unavailable, using Piper:", exc)
                        if not self.piper_ready():
                            raise
                if self._voice is None:
                    try:
                        from piper_tts import PiperVoice
                    except ImportError:
                        from piper import PiperVoice
                    self._voice = ("piper", PiperVoice.load(str(VOICE_MODEL)))
            return self._voice

    def _prime_voice(self):
        # Warm phonemization and inference before the first voice request.
        # The same original voice is used; never play the warm-up phrase.
        if self._voice_primed:
            return
        start=time.perf_counter()
        with self._synthesis_lock:
            kind,voice=self._get_voice()
            if kind=="kokoro":
                phrase="Searching on the internet."
                samples,sr=voice.create(phrase,voice=NATURAL_VOICE,speed=1.04,lang="en-us")
                # The warm-up doubles as a cache for the fixed announcement.
                self._audio_cache[(kind,NATURAL_VOICE,phrase)]=(samples,int(sr))
            else:
                for _ in voice.synthesize("Ready."):
                    pass
            self._voice_primed=True
        print(f"[INTEL:VOICE] {kind} primed in {time.perf_counter()-start:.2f}s")

    def _prime_whisper(self):
        if self._whisper_primed:
            return
        import numpy as np
        model=self._get_whisper()
        # An artificial silent buffer exercises initial inference locally.
        # No microphone is opened and no synthetic transcript is used.
        segments,_=model.transcribe(np.zeros(16000,dtype=np.float32),language="en",
            beam_size=1,best_of=1,temperature=0.,condition_on_previous_text=False,
            vad_filter=False,max_new_tokens=8)
        for _ in segments:
            pass
        self._whisper_primed=True

    @property
    def warming(self):
        return self._warm_thread is not None and self._warm_thread.is_alive()

    def warm_up(self, voice_only=False):
        if (self._shutdown.is_set() or
                (self._warm_thread is not None and self._warm_thread.is_alive())):
            return
        def warm():
            jobs=[(self.speech_ready,self._prime_voice)]
            if not voice_only:
                jobs.insert(0,(self.mic_ready,self._prime_whisper))
            for ready,load in jobs:
                if self._shutdown.is_set():
                    break
                try:
                    if ready():
                        load()
                except Exception as exc:
                    print("[INTEL:VOICE] Preload:",exc)
        self._warm_thread=threading.Thread(target=warm,name="INTEL voice preload",daemon=True)
        self._warm_thread.start()

    def select_voice(self, preference):
        if preference not in ("fast","natural"):
            return "Unknown voice mode."
        if self.mode or (self._warm_thread is not None and self._warm_thread.is_alive()):
            return "Voice is busy or warming. Try again in a moment."
        if preference=="fast" and not self.piper_ready():
            return "Fast Piper voice is not installed. Run python ui.py --setup-voice."
        if preference=="natural" and not self.natural_ready():
            return "Natural Kokoro is not installed. Run python ui.py --setup-natural-voice."
        if self._voice_preference==preference and self._voice is not None:
            return "Voice already in "+preference+" mode."
        with self._voice_lock:
            self._voice_preference=preference
            self._voice=None
            self._natural_failed=False
            self._voice_primed=False
            self._audio_cache.clear()
        self.warm_up(voice_only=True)
        return ("Fast Piper voice selected; warming silently." if preference=="fast"
                else "Natural Kokoro voice selected; warming silently.")

    @classmethod
    def mic_ready(cls):
        return ((stt_assets_ready(STT_MODEL) or stt_assets_ready(FAST_STT_MODEL))
                and cls._has_module("faster_whisper")
                and cls._has_module("sounddevice")
                and cls._has_module("numpy"))

    @property
    def mode(self):
        with self._lock:
            return self._mode

    def _launch(self, mode, fn, *args):
        with self._lock:
            if self._mode or self._shutdown.is_set():
                return False
            self._mode = mode
        if mode=="record":
            self.last_stt_seconds=None
        elif mode=="speak":
            self.first_pcm_at=None
        self._stop.clear()
        self._finish_capture.clear()
        self._thread = threading.Thread(
            target=self._run, args=(fn,args),
            name="INTEL voice", daemon=True)
        self._thread.start()
        return True

    def _run(self, fn, args):
        try:
            fn(*args)
        except Exception as error:
            if not self._shutdown.is_set():
                self.error.emit(str(error))
        finally:
            with self._lock:
                self._mode = ""
            if not self._shutdown.is_set():
                self.level.emit(0.0, [0.0]*24)
                self.finished.emit()

    def _cancelled(self):
        return self._stop.is_set() or self._shutdown.is_set()

    def stop(self):
        self._stop.set()

    def finish_capture(self):
        if self.mode == "record":
            self._finish_capture.set()

    def shutdown(self):
        self._shutdown.set()
        self._stop.set()

    def _meter(self, data, sample_rate):
        import numpy as np
        if self._shutdown.is_set():
            return
        x = np.asarray(data,dtype=np.float32).reshape(-1)
        if x.size == 0:
            return
        peak = float(np.sqrt(np.mean(x*x)))
        level = min(1., max(0., (peak-.008)*6.0))
        if level < .012:
            self.level.emit(0., [0.]*24)
            return
        amplitude = np.abs(np.fft.rfft(x*np.hanning(x.size)))
        frequencies = np.fft.rfftfreq(x.size, 1/sample_rate)
        edges = np.geomspace(70, min(7000, sample_rate/2), 25)
        bands = []
        for lo,hi in zip(edges[:-1],edges[1:]):
            selected = amplitude[(frequencies>=lo)&(frequencies<hi)]
            bands.append(float(selected.mean()) if selected.size else 0.)
        high = max(max(bands),1e-5)
        self.level.emit(level,[math.sqrt(min(1., b/high))*level for b in bands])

    def record(self, continuous=False):
        if not self.mic_ready():
            return False
        return self._launch("record", self._record_and_transcribe, continuous)

    def _record_and_transcribe(self, continuous=False):
        import numpy as np
        import sounddevice as sd
        chunks = []
        device = getattr(_intel_config,"MIC_DEVICE",None)
        sample_rate=16000
        info=sd.query_devices(device,kind="input")
        name=str(info.get("name","Default microphone"))
        try:
            sd.check_input_settings(device=device,channels=1,dtype="float32",samplerate=sample_rate)
        except sd.PortAudioError:
            sample_rate=int(info["default_samplerate"])
            sd.check_input_settings(device=device,channels=1,dtype="float32",samplerate=sample_rate)

        # WebRTC accepts 10/20/30ms 16-bit mono frames. The dependency is
        # optional; older installs keep using the adaptive energy fallback.
        vad=None
        if continuous:
            try:
                import webrtcvad
                vad=webrtcvad.Vad(1)
            except (ImportError,RuntimeError,OSError):
                pass
        blocksize=max(1, int(round(sample_rate*.020)))
        frame_seconds=blocksize/sample_rate
        pre_roll=deque(maxlen=max(1,round(.32/frame_seconds)))
        # Bounded RAM-only fallback for an explicit capture endpoint.
        # Discard it after every capture, never persist it to disk.
        recent_audio=deque(maxlen=max(1,round(8/frame_seconds)))
        forced=False
        votes=deque(maxlen=6)
        noise_floor=.002
        silent=0
        started=False
        max_peak=0.
        timed_out=False
        # A slightly quicker endpoint, still long enough for ordinary pauses.
        # Override in config.py (milliseconds) if words are cut off.
        end_frames=max(1,round(max(350,min(1200,int(getattr(
            _intel_config,"VOICE_END_SILENCE_MS",800))))/1000/frame_seconds))
        self.phase.emit("LISTENING")
        self.mic_activity.emit(f"{name} · waiting for speech" if continuous
                               else f"{name} · recording, click STOP RECORDING")
        print(f"[INTEL:VOICE] Input: {name}, {sample_rate}Hz, endpoint: "
              +("WebRTC VAD" if vad is not None else "adaptive energy"))
        with sd.InputStream(device=device,samplerate=sample_rate,channels=1,
                            dtype="float32",blocksize=blocksize) as stream:
            # Rotate idle capture after 60s; Voice Mode immediately starts another capture.
            for i in range(round((90 if continuous else 30)/frame_seconds)):
                if self._cancelled():
                    break
                if continuous and self._finish_capture.is_set():
                    forced=True
                    if not chunks:
                        chunks.extend(recent_audio)
                    break
                samples,_=stream.read(blocksize)
                frame=samples[:,0].copy()
                if continuous:
                    recent_audio.append(frame)
                self._meter(frame,sample_rate)
                rms=float(np.sqrt(np.mean(frame*frame)))
                peak=float(np.max(np.abs(frame)))
                max_peak=max(max_peak,peak)
                if not continuous:
                    chunks.append(frame)
                    continue
                threshold=max(.0045,min(.07,noise_floor*2.5+.0015))
                if vad is not None:
                    # Match PCM length exactly, including common 44.1/48k devices.
                    data=self._resample(frame,sample_rate,16000)
                    if len(data)!=320:
                        data=np.interp(np.linspace(0,len(data)-1,320),
                                       np.arange(len(data)),data).astype(np.float32)
                    pcm=(np.clip(data,-1.,1.)*32767).astype("<i2").tobytes()
                    detected=bool(vad.is_speech(pcm,16000))
                    # Strong voice energy is a fallback when the speech detector
                    # misses a quiet/accented phrase. A measured noise floor
                    # also prevents VAD hangover from delaying the endpoint.
                    speech=(detected and rms>max(.0015,noise_floor*1.35)) or rms>threshold
                else:
                    speech=rms>threshold
                if not started:
                    pre_roll.append(frame)
                    votes.append(speech)
                    if not speech:
                        noise_floor=.97*noise_floor+.03*rms
                    if sum(votes)>=3:
                        started=True
                        chunks.extend(pre_roll)
                        self.mic_activity.emit("Speech detected · pause briefly to send")
                    elif i>=round(60/frame_seconds)-1:
                        timed_out=True
                        break
                    elif i>0 and i%max(1,round(3/frame_seconds))==0:
                        self.mic_activity.emit(
                            f"Voice Mode · listening · input peak {max_peak:.3f}")
                else:
                    chunks.append(frame)
                    silent=0 if speech else silent+1
                    if silent>=end_frames or len(chunks)>=round(30/frame_seconds):
                        break
        if self._shutdown.is_set() or (continuous and self._stop.is_set()):
            return
        self.level.emit(0.,[0.]*24)
        if timed_out:
            print(f"[INTEL:VOICE] No endpoint start; peak {max_peak:.4f}")
            self.idle_timeout.emit()
            return
        if not chunks:
            self.mic_activity.emit("No speech captured. Check the microphone input.")
            return
        audio=np.concatenate(chunks).astype(np.float32)
        if audio.size<sample_rate*.16 or np.max(np.abs(audio))<.006:
            self.mic_activity.emit("Microphone signal too quiet. Check Windows input level.")
            print(f"[INTEL:VOICE] Rejected quiet capture; peak {max_peak:.4f}")
            return
        if sample_rate!=16000:
            audio=self._resample(audio,sample_rate,16000)
        # Boost a valid quiet utterance without amplifying unchecked silence.
        peak=float(np.max(np.abs(audio)))
        audio=np.clip(audio*min(6.,.65/max(.006,peak)), -1.,1.).astype(np.float32)
        self.phase.emit("TRANSCRIBING")
        started_at=time.perf_counter()
        model=self._get_whisper()
        if continuous and self._cancelled():
            return
        # The live WebRTC endpoint already identified speech. Avoid a second
        # VAD pass discarding a short, quiet phrase or adding extra delay.
        use_stt_vad=vad is None or forced
        kwargs={"vad_filter":use_stt_vad}
        if use_stt_vad:
            kwargs["vad_parameters"]={"threshold":.35,"min_silence_duration_ms":300}
        segments,_=model.transcribe(audio,language="en",beam_size=1,best_of=1,
            temperature=0.0,condition_on_previous_text=False,no_speech_threshold=.8,**kwargs)
        text=" ".join(seg.text.strip() for seg in segments
                      if getattr(seg,"no_speech_prob",0.)<.85).strip()
        self.last_stt_seconds=time.perf_counter()-started_at
        print(f"[INTEL:VOICE] Transcription {self.last_stt_seconds:.2f}s, "
              f"{len(audio)/16000:.2f}s audio, result={bool(text)}")
        if self._shutdown.is_set() or (continuous and self._stop.is_set()):
            return
        if text:
            self.transcript.emit(text)
        else:
            self.mic_activity.emit("Speech detected but no words recognized. Try speaking closer.")

    @staticmethod
    def _resample(samples, source_rate, target_rate):
        import numpy as np
        if source_rate == target_rate:
            return samples
        # Polyphase resampling is available through faster-whisper's PyAV stack
        # only on some systems; use a simple portable linear interpolation.
        size = max(1, round(len(samples)*target_rate/source_rate))
        return np.interp(np.arange(size)*source_rate/target_rate,
                         np.arange(len(samples)),samples).astype(np.float32)

    @staticmethod
    def clean_for_speech(text):
        text = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", str(text), flags=re.I)
        text = re.sub(r"```[\s\S]*?```", " Code is shown in the chat. ", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)",r"\1",text)
        text = re.sub(r"https?://\S+","",text)
        text = re.sub(r"\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)", " equation shown in chat ", text)
        text = re.sub(r"(?m)^\s*[-•]\s+", "", text)
        text = re.sub(r"[*_#`]+","",text)
        text = re.sub(r"\s+"," ",text).strip()
        if len(text)>1300:
            # Keep replies conversational, but don't hide the full text.
            candidate=text[:1300]
            last=max(candidate.rfind("."),candidate.rfind("?"),candidate.rfind("!"))
            text=(candidate[:last+1] if last>700 else candidate.rsplit(" ",1)[0]+".")
            text += " More details are in the chat."
        return text

    @staticmethod
    def _phrases(text, limit=220):
        # Synthesize short sentences rather than the entire response. Split at
        # natural punctuation where possible to reduce first-audio latency.
        for sentence in re.split(r"(?<=[.!?])\s+",text):
            while len(sentence)>limit:
                part=sentence[:limit]
                cut=max(part.rfind(","),part.rfind(";"),part.rfind(":"))
                if cut<60:
                    cut=part.rfind(" ")
                if cut<=0:
                    cut=limit
                else:
                    cut+=1
                yield sentence[:cut].strip()
                sentence=sentence[cut:].strip()
            if sentence.strip():
                yield sentence.strip()

    def speak(self, text):
        text=self.clean_for_speech(text)
        if not text or not self.speech_ready():
            return False
        return self._launch("speak", self._speak, text)

    def start_stream(self):
        if not self.speech_ready() or self.mode:
            return False
        self._stream_text_queue = queue.Queue()
        if self._launch("speak", self._speak, None):
            return True
        self._stream_text_queue = None
        return False

    def feed_stream(self, text):
        if self._stream_text_queue is not None and self.mode == "speak" and not self._cancelled():
            self._stream_text_queue.put(text)

    def feed_status(self,text):
        # Ordered in the same voice pipeline, but tagged so it doesn't
        # masquerade as an answer or update first-response timings.
        if self._stream_text_queue is not None and self.mode=="speak" and not self._cancelled():
            self._stream_text_queue.put(("status",text))

    def finish_stream(self):
        if self._stream_text_queue is not None:
            self._stream_text_queue.put(None)

    def _stream_chunks(self):
        q = self._stream_text_queue
        while q is not None and not self._cancelled():
            try:
                text = q.get(timeout=.05)
            except queue.Empty:
                continue
            if text is None:
                return
            tag="audio"
            if isinstance(text,tuple):
                tag,text=text
            for pcm in self._audio_chunks(text):
                yield tag,pcm

    def _audio_chunks(self, text):
        import numpy as np
        kind, voice = self._get_voice()
        for phrase in self._phrases(text):
            if self._cancelled():
                break
            if kind=="kokoro":
                try:
                    start=time.perf_counter()
                    with self._synthesis_lock:
                        key=(kind,NATURAL_VOICE,phrase)
                        cached=self._audio_cache.get(key)
                        if cached is None:
                            samples,sr=voice.create(phrase,voice=NATURAL_VOICE,
                                                     speed=1.04,lang="en-us")
                            # Cache only exact short spoken phrases, in RAM.
                            if len(phrase)<=80 and len(samples)<=288000:
                                self._audio_cache[key]=(samples,int(sr))
                                while len(self._audio_cache)>24:
                                    self._audio_cache.popitem(last=False)
                        else:
                            samples,sr=cached
                            self._audio_cache.move_to_end(key)
                    print(f"[INTEL:VOICE] Kokoro {'cached' if cached is not None else 'phrase'} "
                          f"({len(phrase)} chars): {time.perf_counter()-start:.3f}s")
                except Exception as exc:
                    self._natural_failed = True
                    with self._voice_lock:
                        self._voice = None
                    raise RuntimeError("Natural voice inference failed; Piper will be used next time if installed: " + str(exc)) from exc
                yield np.asarray(samples,dtype=np.float32).reshape(-1), int(sr)
            else:
                # Hold the lock only during next-chunk synthesis, not playback.
                start=time.perf_counter()
                audio=iter(voice.synthesize(phrase))
                first=True
                while not self._cancelled():
                    try:
                        with self._synthesis_lock:
                            chunk=next(audio)
                    except StopIteration:
                        break
                    if first:
                        print(f"[INTEL:VOICE] Piper first chunk ({len(phrase)} chars): {time.perf_counter()-start:.2f}s")
                        first=False
                    data=np.frombuffer(chunk.audio_int16_bytes,dtype="<i2")
                    yield data.astype(np.float32)/32768.0,int(chunk.sample_rate)

    @staticmethod
    def _thinking_pulse(rate):
        """Soft original 100ms two-tone signal, with fade-in/out."""
        import numpy as np
        n=max(1,int(rate*.10))
        t=np.arange(n,dtype=np.float32)/rate
        envelope=np.sin(np.pi*np.arange(n,dtype=np.float32)/max(1,n-1))**2
        return (.045*envelope*(.72*np.sin(2*np.pi*540*t)+
                              .28*np.sin(2*np.pi*810*t))).astype(np.float32)

    def _speak(self, text):
        import numpy as np
        import sounddevice as sd
        if text is not None:
            self.phase.emit("PREPARING VOICE")
        # Buffer up to two audio phrases; synthesize the next one while playing
        # the current one. A stop immediately cancels playback and queued audio.
        buffer=queue.Queue(maxsize=2)
        abandon=threading.Event()
        def offer(item):
            while not self._cancelled() and not abandon.is_set():
                try:
                    buffer.put(item,timeout=.05)
                    return True
                except queue.Full:
                    pass
            return False
        def produce():
            try:
                source=self._stream_chunks() if text is None else (
                    ("audio",item) for item in self._audio_chunks(text))
                for tag,item in source:
                    if not offer((tag,item)):
                        return
            except Exception as exc:
                offer(("error",exc))
            finally:
                offer(("end",None))
        producer=threading.Thread(target=produce,name="INTEL phrase synthesis",daemon=True)
        producer.start()
        stream=None
        rate=None
        audible=False
        next_pulse=time.monotonic()+.75
        pulses=0
        try:
            # Start the device independently of the first synthesized phrase.
            # A fixed hardware-native sample rate avoids reopen on chunk changes.
            if self._cancelled():
                return
            info=sd.query_devices(kind="output")
            rate=int(info["default_samplerate"])
            try:
                stream=sd.OutputStream(samplerate=rate,channels=1,
                                       dtype="float32",latency="low")
                stream.start()
            except sd.PortAudioError:
                if stream is not None:
                    stream.close()
                    stream=None
                stream=sd.OutputStream(samplerate=rate,channels=1,dtype="float32")
                stream.start()
            while not self._cancelled():
                try:
                    tag,payload=buffer.get(timeout=.03)
                except queue.Empty:
                    if (text is None and self.thinking_cues and not audible
                            and pulses<3 and time.monotonic()>=next_pulse):
                        pulse=self._thinking_pulse(rate)
                        stride=max(128,int(rate*.010))
                        # The actual reply always wins. Interrupt the cue as
                        # soon as speech PCM arrives, and never time it as TTS.
                        for offset in range(0,len(pulse),stride):
                            if self._cancelled() or not buffer.empty():
                                break
                            stream.write(pulse[offset:offset+stride].reshape(-1,1))
                        pulses+=1
                        next_pulse=time.monotonic()+3.5
                    continue
                if tag=="end":
                    break
                if tag=="error":
                    raise payload
                samples,sr=payload
                if not len(samples):
                    continue
                if sr!=rate:
                    samples=self._resample(samples,sr,rate)
                block=max(128,int(rate*.020))
                for start in range(0,len(samples),block):
                    if self._cancelled():
                        break
                    frame=samples[start:start+block]
                    stream.write(frame.reshape(-1,1))
                    if tag=="audio" and not audible:
                        self.first_pcm_at=time.perf_counter()
                        self.phase.emit("RESPONDING")
                        audible=True
                    elif tag=="status":
                        next_pulse=time.monotonic()+3.5
                    self._meter(frame,rate)
        finally:
            abandon.set()
            if stream is not None:
                try:
                    if self._cancelled(): stream.abort()
                    else: stream.stop()
                finally:
                    stream.close()
            # Serialize model reuse; the UI remains responsive while inference
            # finishes a cancelled phrase.
            producer.join()
            if text is None:
                self._stream_text_queue = None


# ==========================================
# INTEL BACKGROUND WORKER
# ==========================================

class IntelWorker(QObject):

    ready = Signal()

    response = Signal(str, float)
    progress = Signal(str)
    model_selected = Signal(str)
    route_selected = Signal(str, str)
    internet_progress = Signal(str, int, int)
    sources_ready = Signal(object)
    memory_stats = Signal(object)
    edit_proposed = Signal(object, float)
    deep_research_progress = Signal(object)
    deep_research_result = Signal(object)
    deep_research_failed = Signal(str)
    deep_research_cancelled = Signal()

    error = Signal(str)

    stopped = Signal()

    def __init__(self):

        super().__init__()

        self.intel = None
        self.ram_timer = None

    # ======================================
    # INITIALIZE LOCAL AI
    # ======================================

    @Slot()
    def initialize(self):

        try:

            self.intel = Intel()
            self.intel.brain.selection_callback = self.model_selected.emit
            self.intel.routing_callback = self.route_selected.emit
            internet=getattr(self.intel,"internet",None)
            if internet is not None:
                internet.progress_callback=self.internet_progress.emit

            # Run memory-pressure checks on the inference worker's own
            # event loop, never concurrently with native model inference.
            self.ram_timer=QTimer(self)
            self.ram_timer.setInterval(20000)
            self.ram_timer.timeout.connect(self.trim_idle_models)
            self.ram_timer.start()
            self.ready.emit()
            self.collect_memory_stats()

        except Exception as error:

            self.error.emit(
                f"Initialization failed: {error}"
            )

    # ======================================
    # NORMAL AI PROCESSING
    # ======================================

    def _stream_callback(self):
        pending = []
        last = [0.0]
        def flush():
            if pending:
                self.progress.emit("".join(pending))
                pending.clear()
                last[0] = time.monotonic()
        def callback(piece):
            pending.append(piece)
            if time.monotonic()-last[0] >= .065:
                flush()
        return callback, flush

    @Slot(str, bool)
    def process(self, command, conversational=False):
        if self.intel is None:
            self.error.emit("Neural engine unavailable.")
            return
        try:
            start=time.perf_counter()
            callback,flush=self._stream_callback()
            answer=self.intel.process(command,on_chunk=callback,conversational=conversational)
            flush()
            self.sources_ready.emit(list(getattr(self.intel.internet,"last_sources",[]) or []))
            self.response.emit(str(answer),time.perf_counter()-start)
            self.collect_memory_stats()
        except Exception as error:
            self.error.emit(str(error))

    @Slot()
    def trim_idle_models(self):
        if self.intel is not None:
            trim=getattr(self.intel.brain,"trim_idle",None)
            try:
                if callable(trim) and trim():
                    self.collect_memory_stats()
            except Exception as exc:
                print("[INTEL:BRAIN] Idle RAM check:",type(exc).__name__)

    @Slot()
    def collect_memory_stats(self):
        if self.intel is None:
            return
        try:
            import config as cfg
            m=self.intel.memory
            turns,facts=m.health()
            path=Path(cfg.DATABASE_PATH)
            byte_count=sum(p.stat().st_size for p in (path,Path(str(path)+"-wal"),Path(str(path)+"-shm")) if p.exists())
            self.memory_stats.emit({"turns":turns,"facts":facts,"max_turns":m.max_turns,
                 "bytes":byte_count,"enabled":m.enabled,
                 "context":dict(getattr(self.intel.brain,"last_context_usage",{}) or {}),
                 "resident_models":list(getattr(self.intel.brain,"models",{}))})
        except Exception as exc:
            print("[INTEL:MEMORY] Statistics unavailable:",type(exc).__name__)

    @Slot(str, str, object)
    def process_deep_research(self,topic,depth,cancel_event):
        if self.intel is None:
            self.deep_research_failed.emit("Neural engine unavailable.")
            return
        try:
            # Use the same serialized, memory-aware 4B model as normal INTEL.
            engine=ResearchEngine(self.intel.brain,self.intel.internet,
                                  getattr(self.intel,"_safe_query",None))
            report=engine.run(topic,depth,cancel_event,self.deep_research_progress.emit)
            self.deep_research_result.emit(report)
        except ResearchCancelled:
            self.deep_research_cancelled.emit()
        except ResearchError as exc:
            self.deep_research_failed.emit(str(exc))
        except Exception as exc:
            self.deep_research_failed.emit("Research failed: "+type(exc).__name__+". Check the model and network, then retry.")
        finally:
            self.collect_memory_stats()

    @Slot(str, object, bool)
    def process_screen(self, question, image_bytes, conversational=False):
        if self.intel is None:
            self.error.emit("Neural engine unavailable.")
            return
        try:
            start=time.perf_counter()
            callback,flush=self._stream_callback()
            answer=ScreenReader.answer(question,image_bytes,self.intel.brain,
                                       on_chunk=callback,conversational=conversational)
            flush()
            self.response.emit(str(answer),time.perf_counter()-start)
        except Exception as error:
            self.error.emit("Screen analysis failed: "+str(error))

    @Slot(str, str)
    def propose_edit(self, path, instruction):
        if self.intel is None:
            self.error.emit("Neural engine unavailable.")
            return
        try:
            start=time.perf_counter()
            proposal=plan_edit(path,instruction,self.intel.brain)
            self.edit_proposed.emit(proposal,time.perf_counter()-start)
        except Exception as error:
            self.error.emit("Edit not applied: "+str(error))

    # ======================================
    # GRACEFUL SHUTDOWN
    # ======================================

    @Slot()
    def shutdown(self):

        try:

            if self.ram_timer is not None:
                self.ram_timer.stop()

            if self.intel is not None:

                self.intel.shutdown()

                self.intel = None

        except Exception as error:

            print(
                "[INTEL:SHUTDOWN]",
                error
            )

        finally:

            self.stopped.emit()


# ==========================================
# INTEL MAIN APPLICATION WINDOW
# ==========================================

class IntelWindow(QMainWindow):

    request = Signal(str, bool)
    screen_request = Signal(str, object, bool)
    edit_request = Signal(str, str)
    deep_research_request = Signal(str, str, object)

    shutdown_requested = Signal()

    memory_stats_request = Signal()

    def __init__(self):

        super().__init__()

        self.setWindowTitle(
            "INTEL | Personal Intelligence System"
        )

        self.resize(1200, 780)

        self.setMinimumSize(
            850, 600
        )

        self.is_ready = False
        self.busy = False
        self.closing = False
        # Ordinary launch is active voice; background launch waits for wake phrase.
        self._tray_resident = False
        self.in_tray = False
        self._background_requested = False
        self._exit_requested = False
        self.tray_icon = None
        self._tray_icon_state = None
        self._tray_icon_cache = {}

        self._auto_voice_start=True
        self._reviewing=False
        self.research_mode_active=False
        self.research_dialog=None

        self.window_animation = None
        self.exit_animation = None

        self.pending_capture = None
        self._response_sources=[]
        self._last_preview_draw=0.0
        self.voice_engine = IntelVoice()
        self.voice_stage = ""
        self.voice_on = False
        self.mic_buttons=[]
        self.standby_buttons=[]
        self.discard_voice_turn = False
        self.talk_enabled = False
        self.wake_standby = False
        self.automatic_capture = False
        self.empty_talk_turns = 0
        self.pending_voice_text = ""
        self.screen_context = False
        self.context_buttons = []
        self.edit_buttons = []
        self.edit_path = None
        self._screen_from_context = False
        self.stream_preview = ""
        self.stream_pending = ""
        self.stream_seen = False
        self.stream_started = False
        self.stream_suppressed = False
        self.stream_spoken_chars = 0
        self.stream_capped = False
        self.web_request = False
        self.internet_started_at = None
        self.internet_eta = None
        self.internet_kind = None
        self.request_conversational = False
        self.request_started = None
        self.first_text_seconds = None
        self.first_audio_seconds = None
        self.first_phrase_at = None
        self.stt_seconds = None
        self.response_seconds = None
        self.talk_timer = QTimer(self)
        self.talk_timer.setSingleShot(True)
        self.talk_timer.timeout.connect(self.start_talk_turn)
        self.voice_destination = "main"
        self.voice_engine.level.connect(self.on_audio_level)
        self.voice_engine.phase.connect(self.on_voice_phase)
        self.voice_engine.transcript.connect(self.on_voice_transcript)
        self.voice_engine.finished.connect(self.on_voice_finished)
        self.voice_engine.error.connect(self.on_voice_error)
        self.voice_engine.idle_timeout.connect(self.on_talk_timeout)
        self.voice_engine.mic_activity.connect(self.on_mic_activity)
        self.internet_timer=QTimer(self)
        self.internet_timer.setInterval(1000)
        self.internet_timer.timeout.connect(self._check_internet_eta)
        self.response_timer = QTimer(self)
        self.response_timer.setSingleShot(True)
        self.response_timer.timeout.connect(self.finish_response_pulse)

        # Build main interface

        self.build_ui()

        self.apply_theme()

        # Initialize floating desktop assistant

        self.overlay = IntelOverlay(
            NeuralCore()
        )

        self.overlay.restore_requested.connect(self.restore_from_overlay)
        self.overlay.activate_requested.connect(self.activate_from_island)
        self.overlay.pause_requested.connect(self.end_talk)
        self.overlay.memory_clear_requested.connect(self.clear_island_memory)
        self.overlay.stats_requested.connect(self.request_island_stats)
        self.overlay.theme_changed.connect(self.apply_island_tint)
        self.apply_island_tint(self.overlay.palette_data)
        self.overlay.PANEL_HEIGHT += 96
        self.overlay.panel.layout().addLayout(self.create_voice_controls("overlay"))
        self.overlay.panel.layout().addLayout(self.create_context_controls("overlay"))
        QTimer.singleShot(0,self.overlay.present)
        self._create_tray()
        self._tray_resident=self.tray_icon is not None and self.tray_icon.isVisible()
        self.refresh_voice_controls()
        self.refresh_context_controls()

        self.set_state("BOOTING")

        # Initialize local AI backend

        # Warm local voice models in parallel with asynchronous backend startup.
        # No microphone or speaker is opened until Voice Mode is selected.
        self.voice_engine.warm_up()
        self.initialize_backend()

    # ======================================
    # BUILD MAIN UI
    # ======================================

    def build_ui(self):

        root = QWidget()

        self.setCentralWidget(root)

        main = QVBoxLayout(root)

        main.setContentsMargins(
            24, 20, 24, 16
        )

        main.setSpacing(18)

        # ==================================
        # HEADER
        # ==================================

        header = QHBoxLayout()

        logo = QLabel("INTEL")

        logo.setObjectName("Logo")

        subtitle = QLabel(
            "Personal intelligence system"
        )

        subtitle.setObjectName(
            "Muted"
        )

        identity = QVBoxLayout()

        identity.addWidget(logo)
        identity.addWidget(subtitle)

        header.addLayout(identity)

        header.addStretch()

        self.status = QLabel(
            "INITIALIZING"
        )

        self.status.setObjectName(
            "Status"
        )

        self.status.setMinimumWidth(224)
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(
            self.status
        )

        # Dedicated ambient mode button

        ambient_button = QPushButton(
            "AMBIENT MODE"
        )

        ambient_button.setMinimumHeight(44)

        ambient_button.setToolTip(
            "Minimize INTEL into its floating assistant"
        )

        ambient_button.clicked.connect(
            self.showMinimized
        )

        header.addWidget(
            ambient_button
        )

        main.addLayout(header)

        # ==================================
        # MAIN WORKSPACE
        # ==================================

        workspace = QHBoxLayout()

        workspace.setSpacing(18)

        # ==================================
        # LEFT NEURAL CORE SIDEBAR
        # ==================================

        sidebar = QFrame()

        sidebar.setObjectName("Panel")

        sidebar.setFixedWidth(296)

        sidebar_layout = QVBoxLayout(
            sidebar
        )

        sidebar_layout.setContentsMargins(
            16, 20, 16, 20
        )

        sidebar_layout.setSpacing(12)

        core_title = QLabel(
            "NEURAL CORE"
        )

        core_title.setObjectName(
            "Section"
        )

        sidebar_layout.addWidget(
            core_title
        )

        self.core = NeuralCore()

        sidebar_layout.addWidget(self.core, 1)

        self.core_status = QLabel(
            "INITIALIZING ENGINE"
        )

        self.core_status.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.core_status.setObjectName(
            "Accent"
        )

        sidebar_layout.addWidget(
            self.core_status
        )

        information = [
            ("Model", "1.7B + 4B"),
            ("Task depth", "—"),
            ("Inference", "Local"),
            ("Memory", "SQLite"),
            ("Math", "KaTeX"),
            ("Screen", "On demand"),
        ]
        details = QGridLayout()
        details.setHorizontalSpacing(12)
        details.setVerticalSpacing(8)
        for index, (heading, value) in enumerate(information):
            label = QLabel(heading)
            label.setObjectName("Muted")
            content = QLabel(value)
            content.setObjectName("Value")
            if heading=="Model":
                self.model_value_label=content
                content.setToolTip("Active inference model. Say fast mode, deep mode, auto mode, or model status.")
            if heading=="Task depth":
                self.task_depth_label=content
                content.setToolTip("QUICK: 1.7B; STANDARD or DEEP: 4B. Based on task and context.")
            content.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            details.addWidget(label, index, 0)
            details.addWidget(content, index, 1)
        sidebar_layout.addLayout(details)
        sidebar_layout.addSpacing(7)

        self.latency = QLabel(
            "RESPONSE TIME: —"
        )

        self.latency.setObjectName("Muted")
        self.latency.setWordWrap(True)
        self.latency.setToolTip("First audio = first PCM block submitted to the audio device, measured from response request. Physical speaker latency is additional. Recognition is timed separately.")

        sidebar_layout.addWidget(
            self.latency
        )

        workspace.addWidget(
            sidebar
        )

        # ==================================
        # RIGHT CHAT PANEL
        # ==================================

        chat_panel = QFrame()

        chat_panel.setObjectName(
            "Panel"
        )

        chat_layout = QVBoxLayout(
            chat_panel
        )

        chat_layout.setContentsMargins(
            20, 18, 20, 18
        )

        chat_layout.setSpacing(14)

        chat_title = QLabel(
            "VOICE TRANSCRIPT"
        )

        chat_title.setObjectName(
            "Section"
        )

        chat_layout.addWidget(
            chat_title
        )

        # ==================================
        # LATEX-ENABLED CHAT
        # ==================================

        self.chat = MathChat()

        chat_layout.addWidget(
            self.chat,
            1
        )

        print(
            "[INTEL:UI] Chat renderer:",
            type(self.chat).__name__
        )

        # No typed command interface or shortcut chat actions.
        guide=QLabel("Speak naturally · Say “shutdown” to return to standby.")
        guide.setObjectName("Muted")
        guide.setWordWrap(True)
        chat_layout.addWidget(guide)
        self.research_button=QPushButton("DEEP RESEARCH · PDF")
        self.research_button.setMinimumHeight(42)
        self.research_button.setToolTip("Open a typed-only local research workspace with PDF export; microphone pauses.")
        self.research_button.setEnabled(False)
        self.research_button.clicked.connect(self.open_deep_research)
        chat_layout.addWidget(self.research_button)
        chat_layout.addLayout(self.create_voice_controls("main"))
        chat_layout.addLayout(self.create_context_controls("main"))
        self.live_preview = QLabel("")
        self.live_preview.setObjectName("Muted")
        self.live_preview.setTextFormat(Qt.TextFormat.PlainText)
        self.live_preview.setWordWrap(True)
        self.live_preview.setMaximumHeight(50)
        self.live_preview.hide()
        chat_layout.addWidget(self.live_preview)
        self.voice_info = QLabel("Initializing voice · microphone starts when the models are ready.")
        self.voice_info.setObjectName("Muted")
        self.voice_info.setWordWrap(True)
        chat_layout.addWidget(self.voice_info)


        workspace.addWidget(
            chat_panel,
            1
        )

        main.addLayout(
            workspace,
            1
        )

        # ==================================
        # FOOTER
        # ==================================

        footer = QHBoxLayout()

        version = QLabel(
            "INTEL / STREAMING"
        )

        version.setObjectName(
            "Muted"
        )

        privacy = QLabel(
            "PRIVATE  •  LOCAL  •  INTELLIGENT"
        )

        privacy.setObjectName(
            "Muted"
        )

        footer.addWidget(version)

        footer.addStretch()

        footer.addWidget(privacy)

        main.addLayout(footer)

        self.add_message(
            "SYSTEM",
            "Initializing local neural engine..."
        )

    # ======================================
    # BACKEND THREAD INITIALIZATION
    # ======================================

    def apply_island_tint(self,colors):
        self.apply_theme(colors)
        if hasattr(self.chat,"set_tint"):
            self.chat.set_tint(colors)

    def _sync_island(self):
        if not hasattr(self,"overlay"):
            return
        main_visible=bool(self.isVisible() and not self.isMinimized() and not self.in_tray)
        self.overlay.set_activity(self.talk_enabled,self.wake_standby,
                                  self.voice_engine.mode=="record" and self.talk_enabled
                                  and not self.discard_voice_turn
                                  and self.voice_stage in ("","LISTENING"),
                                  main_visible)
        self.overlay.set_available(self.is_ready and not self.busy and not self.closing and not self._reviewing and not self.research_mode_active)
        self.overlay.activate_button.setEnabled(not self.research_mode_active and not self.closing)

    @Slot()
    def request_island_stats(self):
        if self.is_ready and not self.busy and not self.closing:
            self.memory_stats_request.emit()

    @Slot()
    def activate_from_island(self):
        if self.closing or self.research_mode_active:
            return
        if self.in_tray:
            self.show_wake_window()
        elif not self.isMinimized():
            self.showMinimized()
        self.set_interaction_mode(True,standby=False)
        self._sync_island()
        self.overlay.present()

    @Slot()
    def clear_island_memory(self):
        if self.research_mode_active or self.closing or self.busy or not self.is_ready or self._reviewing:
            return
        self._reviewing=True
        self.talk_timer.stop()
        self.pending_voice_text=""
        if self.voice_engine.mode:
            self.discard_voice_turn=True
            self.voice_engine.stop()
            self.voice_engine.finish_stream()
        self.set_state("AWAITING APPROVAL")
        answer=QMessageBox.question(self.overlay,"Clear conversation history?",
            "Delete the saved conversation history and pending requests? Explicit saved facts and profile entries are kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        self._reviewing=False
        if self.closing:
            return
        if answer!=QMessageBox.StandardButton.Yes:
            self.set_state("ONLINE" if self.talk_enabled else "MIC PAUSED")
            self.refresh_voice_controls()
            self._resume_voice()
            return
        self._reset_stream()
        self.stream_suppressed=True
        self.busy=True
        self.set_controls(False)
        self.set_state("PROCESSING")
        # Exact existing local memory command; never a generated action.
        self.request.emit("clear conversation history",False)

    @Slot(object)
    def on_research_sources(self,cards):
        self._response_sources=list(cards or [])[:5]

    @Slot()
    def open_deep_research(self):
        if self.closing or not self.is_ready or self.busy or self._reviewing:
            return
        if self.research_mode_active:
            if self.research_dialog is not None:
                self.research_dialog.raise_()
            return
        self.research_mode_active=True
        # Stop any ongoing capture/playback and discard late recognition.
        # Resume Voice must be selected explicitly once research closes.
        self.end_talk("Deep Research · microphone and spoken replies paused.")
        if self.screen_context:
            self.toggle_screen_context()
        self.edit_path=None
        self.stream_suppressed=True
        if self.research_dialog is None:
            self.research_dialog=ResearchDialog(self)
            self.research_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.research_dialog.start_requested.connect(self.start_deep_research)
            self.research_dialog.finished.connect(self.finish_deep_research_mode)
        self.refresh_voice_controls()
        self.research_dialog.show()
        self.research_dialog.raise_()
        self.research_dialog.activateWindow()

    @Slot(str,str,object)
    def start_deep_research(self,topic,depth,cancel_event):
        if not self.research_mode_active or self.closing or self.busy or not self.is_ready:
            self.research_dialog.on_failed("INTEL is not ready for research.")
            return
        self.busy=True
        self.stream_suppressed=True
        self.task_depth_label.setText("DEEP RESEARCH")
        self.model_value_label.setText("DEEP · 4B")
        self.set_state("PROCESSING")
        self.set_controls(False)
        self.deep_research_request.emit(topic,depth,cancel_event)

    @Slot(object)
    def update_deep_research(self,data):
        if not self.research_mode_active or self.closing:return
        stage=data.get("stage")
        if stage=="Searching":self.set_state("SEARCHING INTERNET")
        elif stage in ("Reading","Writing","Synthesizing"):self.set_state("ANALYZING SOURCES")
        self.research_dialog.on_progress(data)

    @Slot(object)
    def complete_deep_research(self,report):
        if self.closing or not self.research_mode_active:return
        if self.research_dialog.cancel_event and self.research_dialog.cancel_event.is_set():
            self.cancel_deep_research();return
        self.busy=False
        self.set_state("MIC PAUSED")
        self.set_controls(True)
        self.research_dialog.on_result(report)
        self.add_message("SYSTEM","Deep Research finished: "+str(report.get("topic","Research topic"))+". See the research workspace for the report and PDF.")

    @Slot(str)
    def fail_deep_research(self,message):
        if self.closing or not self.research_mode_active:return
        self.busy=False
        self.set_state("MIC PAUSED")
        self.set_controls(True)
        self.research_dialog.on_failed(message)

    @Slot()
    def cancel_deep_research(self):
        if self.closing or not self.research_mode_active:return
        self.busy=False
        self.set_state("MIC PAUSED")
        self.set_controls(True)
        self.research_dialog.on_cancelled()

    @Slot(int)
    def finish_deep_research_mode(self,result):
        self.research_mode_active=False
        self.research_dialog=None
        if self.closing:return
        self.voice_info.setText("Research workspace closed · microphone remains paused. Select Resume Voice to listen.")
        self.set_state("MIC PAUSED")
        self.set_controls(self.is_ready and not self.busy)

    def create_voice_controls(self, destination):
        row=QHBoxLayout()
        mic=QPushButton("PAUSE MIC")
        mic.setMinimumHeight(42)
        mic.setAccessibleName("Pause microphone or resume voice")
        mic.clicked.connect(self._toggle_mic)
        standby=QPushButton("STANDBY")
        standby.setMinimumHeight(42)
        standby.setAccessibleName("Return to wake standby")
        standby.setToolTip("Hide INTEL and wait for Hey Intel. The microphone remains active.")
        standby.clicked.connect(lambda checked=False: self.enter_background_standby())
        row.addWidget(mic,1)
        row.addWidget(standby,1)
        self.mic_buttons.append(mic)
        self.standby_buttons.append(standby)
        return row

    def _toggle_mic(self,checked=False):
        if self.research_mode_active:return
        if self.talk_enabled or (not self.is_ready and self._auto_voice_start):
            self.end_talk("Microphone paused · click Resume Voice to listen again.")
        else:
            self._auto_voice_start=True
            self.set_interaction_mode(True,standby=False)

    def create_context_controls(self, destination):
        row = QHBoxLayout()
        screen = QPushButton("SCREEN OFF")
        screen.setMinimumHeight(38)
        screen.setToolTip("Opt in to fresh local OCR screen context for each question in ambient mode")
        screen.clicked.connect(lambda checked=False: self._with_context_review(self.toggle_screen_context))
        edit = QPushButton("EDIT FILE")
        edit.setMinimumHeight(38)
        edit.setToolTip("Select one local text/code file, describe a change, then review the diff")
        edit.clicked.connect(lambda checked=False: self._with_context_review(self.choose_edit_file))
        row.addWidget(screen)
        row.addWidget(edit)
        self.context_buttons.append(screen)
        self.edit_buttons.append(edit)
        return row

    def refresh_context_controls(self):
        idle = self.is_ready and not self.busy and not self.voice_stage and not self.closing and not self._reviewing and not self.research_mode_active
        for button in self.context_buttons:
            button.setText("SCREEN ON" if self.screen_context else "SCREEN OFF")
            button.setStyleSheet("color:#72ffc7;border:1px solid #72ffc7;" if self.screen_context else "")
            button.setEnabled(not self.closing and not self.research_mode_active and (self.screen_context or (idle and not self.edit_path)))
        for button in self.edit_buttons:
            button.setText("CANCEL EDIT" if self.edit_path else "EDIT FILE")
            button.setStyleSheet("color:#b29aff;" if self.edit_path else "")
            button.setEnabled(idle and not self.screen_context)

    def _with_context_review(self, action):
        # Prevent a between-turn timer opening the microphone inside a picker.
        if self._reviewing or self.closing:
            return
        self._reviewing=True
        self.talk_timer.stop()
        self.refresh_voice_controls()
        try:
            action()
        finally:
            self._reviewing=False
            self.refresh_voice_controls()
            self._resume_voice()

    def toggle_screen_context(self):
        if self.closing:
            return
        if self.screen_context:
            self.screen_context=False
            self.status.setText(self.status.text().replace(" · SCREEN ON",""))
            self.overlay.status.setText(self.overlay.status.text().replace(" · SCREEN ON",""))
            self.overlay.core.setToolTip("INTEL")
            if hasattr(self.overlay,"set_screen_context"):
                self.overlay.set_screen_context(False)
            if self._screen_from_context and self.pending_capture is not None:
                self.pending_capture.stop()
                self.pending_capture.deleteLater()
                self.pending_capture=None
                self.busy=False
                self.stream_suppressed=True
                if self.voice_engine.mode=="speak":
                    self.voice_engine.stop()
                    self.voice_engine.finish_stream()
                elif self.talk_enabled:
                    self.talk_timer.start(140)
                if self.isMinimized():
                    self.overlay.present()
                self.set_state("ONLINE")
                self.set_controls(True)
            self.voice_info.setText("Screen context off. No further screenshots.")
            self.refresh_context_controls()
            return
        if self.busy or self.voice_stage or not self.is_ready or self.edit_path:
            return
        parent=self.overlay if self.isMinimized() else self
        answer=QMessageBox.question(parent,"Enable screen context?",
            "INTEL will capture the visible monitor once per question while SCREEN ON. "
            "The frame is processed locally by Tesseract OCR; it is not recorded or saved. "
            "Screen context can include private text, so close anything you do not want analysed. "
            "This reads text, not images or diagrams. Enable?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.screen_context=True
        self.status.setText(self.status.text()+" · SCREEN ON")
        self.overlay.status.setText(self.overlay.status.text()+" · SCREEN ON")
        self.overlay.core.setToolTip("SCREEN ON: a fresh frame is captured for each question.")
        if hasattr(self.overlay,"set_screen_context"):
            self.overlay.set_screen_context(True)
        self.refresh_context_controls()
        self.voice_info.setText("Screen context on · ask questions from ambient mode")
        if not self.isMinimized():
            self.showMinimized()
        self.overlay.answer.setPlainText("Screen context enabled. Ask about what is currently visible.")

    def choose_edit_file(self):
        if self.closing or self.busy or self.voice_stage or self.screen_context:
            return
        if self.edit_path:
            self.edit_path=None
            self.voice_info.setText("File selection cancelled.")
            self.refresh_context_controls()
            return
        parent=self.overlay if self.isMinimized() else self
        name,_=QFileDialog.getOpenFileName(parent,"Choose one text or code file",
               str(Path.home()),"Text and code (*.txt *.md *.py *.js *.ts *.jsx *.tsx *.html *.css *.json *.csv *.tex *.c *.cpp *.h *.java *.kt *.xml *.yaml *.yml *.toml *.ini *.sql *.rs *.go);;All files (*)")
        if not name:
            return
        try:
            self.edit_path=validate_path(name)
        except Exception as exc:
            QMessageBox.warning(parent,"Cannot edit file",str(exc))
            return
        self.voice_info.setText(f"Selected {self.edit_path.name} · say your edit instruction")
        self.refresh_context_controls()
        if self.isMinimized():
            self.overlay.answer.setPlainText(f"Selected {self.edit_path.name}. Say the edit instruction.")

    @Slot(object, float)
    def on_edit_proposed(self, proposal, elapsed):
        if self.closing:
            return
        # Hold voice capture throughout the manual diff review.
        self.busy=False
        self._reviewing=True
        self.talk_timer.stop()
        self.set_controls(False)
        self.set_state("AWAITING APPROVAL")
        parent=self.overlay if self.isMinimized() else self
        dialog=QDialog(parent)
        dialog.setWindowTitle("Review proposed file edit")
        dialog.resize(950,640)
        layout=QVBoxLayout(dialog)
        path_label=QLabel(str(proposal.path))
        path_label.setTextFormat(Qt.TextFormat.PlainText)
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        layout.addWidget(QLabel("Review the exact changes. Apply creates a backup; it does not run any code."))
        diff=QPlainTextEdit()
        diff.setReadOnly(True)
        diff.setPlainText(proposal.diff)
        diff.setStyleSheet("font-family: Consolas, monospace;")
        layout.addWidget(diff,1)
        buttons=QDialogButtonBox()
        apply=buttons.addButton("Apply changes",QDialogButtonBox.ButtonRole.AcceptRole)
        cancel=buttons.addButton("Cancel",QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setDefault(True)
        apply.setAutoDefault(False)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted=dialog.exec()==QDialog.DialogCode.Accepted
        self._reviewing=False
        if self.closing:
            return
        if accepted:
            try:
                backup=apply_approved_edit(proposal)
                message=f"Updated {proposal.path.name}. Backup: {backup.name}."
            except Exception as exc:
                message="No edit applied: "+str(exc)
        else:
            message="Edit cancelled. File unchanged."
        self.add_message("INTEL",message)
        self.overlay.show_answer(message,elapsed)
        self.latency.setText(f"EDIT PLAN: {elapsed:.2f} s")
        self.voice_info.setText(message)
        self.set_state("ONLINE" if self.talk_enabled else "MIC PAUSED")
        self.set_controls(True)
        self._speak_local_status(message)

    def _reset_stream(self):
        self._response_sources=[]
        self._last_preview_draw=0.0
        self.stream_preview=""
        self.stream_pending=""
        self.stream_seen=False
        self.stream_started=False
        self.stream_suppressed=False
        self.stream_spoken_chars=0
        self.stream_capped=False
        self.web_request=False
        self.internet_started_at=None
        self.internet_eta=None
        self.internet_kind=None
        self.internet_timer.stop()
        self.request_started=time.perf_counter()
        self.first_text_seconds=None
        self.first_audio_seconds=None
        self.first_phrase_at=None
        self.stt_seconds=(self.voice_engine.last_stt_seconds if self.request_conversational else None)
        self.response_seconds=None
        self.live_preview.hide()
        self.task_depth_label.setText("Assessing")
        self.task_depth_label.setToolTip("Assessing task complexity")
        self.latency.setText("RESPONSE TIME: —")

    def _refresh_latency(self):
        lines=[]
        if self.first_text_seconds is not None:
            lines.append(f"FIRST TEXT: {self.first_text_seconds:.2f} s")
        if self.first_audio_seconds is not None:
            lines.append(f"FIRST AUDIO: {self.first_audio_seconds:.2f} s")
        if self.response_seconds is not None:
            lines.append(f"TEXT COMPLETE: {self.response_seconds:.2f} s")
        if self.stt_seconds is not None:
            lines.append(f"RECOGNITION: {self.stt_seconds:.2f} s")
        if self.first_phrase_at is not None and self.first_audio_seconds is not None:
            elapsed=self.request_started+self.first_audio_seconds-self.first_phrase_at
            lines.append(f"VOICE QUEUE + TTS: {max(0.,elapsed):.2f} s" if self.web_request
                         else f"TTS + OUTPUT: {max(0.,elapsed):.2f} s")
        if lines:
            self.latency.setText("\n".join(lines))

    def _start_voice_output(self,waiting=False):
        if self.stream_started:
            return True
        if not self.voice_on or self.stream_suppressed or self.stream_capped:
            return False
        if not self.voice_engine.start_stream():
            # The response slot can still try its one-shot speech fallback.
            return False
        self.stream_started=True
        if not waiting:
            self.on_voice_phase("PREPARING VOICE")
        return True

    @staticmethod
    def _first_phrase_boundary(raw,final=False):
        # Prefer punctuation; otherwise take the first 5–8 complete words
        # of a long answer. Never cut a word or a number in the middle.
        words=list(re.finditer(r"\S+\s+",raw))
        clause=re.search(r"(?<=[.!?;,])\s+",raw)
        if clause and clause.end()<=70:
            return clause.end()
        if len(words)>=8 and words[5].end()>=20:
            # On the first phrase only; later phrases stay longer and natural.
            return words[5].end()
        if not final and clause and clause.end()<=100:
            return clause.end()
        return 0

    def _send_voice_phrase(self, phrase):
        if not self.voice_on or self.stream_suppressed or self.stream_capped:
            return
        cleaned=self.voice_engine.clean_for_speech(phrase)
        if not cleaned:
            return
        if self.stream_spoken_chars+len(cleaned)>1300:
            self.stream_capped=True
            cleaned="More details are in the chat."
        if not self.stream_started and not self._start_voice_output():
            return
        if self.first_phrase_at is None:
            self.first_phrase_at=time.perf_counter()
            self.on_voice_phase("PREPARING VOICE")
        self.stream_spoken_chars+=len(cleaned)
        self.voice_engine.feed_stream(cleaned)

    def _drain_speech(self, final=False):
        # Hold incomplete code fences and math until closed. Speak complete
        # sentences, or a long clause, rather than waiting for all tokens.
        while self.stream_pending and not self.stream_capped and not self.stream_suppressed:
            raw=self.stream_pending
            fence=raw.find("```")
            if fence==0:
                close=raw.find("```",3)
                if close<0:
                    if final:
                        self.stream_pending=""
                        self._send_voice_phrase("Code is shown in the chat.")
                    return
                self.stream_pending=raw[close+3:]
                self._send_voice_phrase("Code is shown in the chat.")
                continue
            if fence>0:
                self.stream_pending=raw[fence:]
                self._send_voice_phrase(raw[:fence])
                continue
            # Avoid reading an incomplete LaTeX expression or partial code fence.
            if (raw.count(r"\(")>raw.count(r"\)") or raw.count(r"\[")>raw.count(r"\]")) and not final:
                return
            first_boundary=(self._first_phrase_boundary(raw,final)
                            if self.stream_spoken_chars==0 else 0)
            if first_boundary:
                end=first_boundary
                self.stream_pending=raw[end:]
                self._send_voice_phrase(raw[:end])
                continue
            if final:
                self.stream_pending=""
                self._send_voice_phrase(raw)
                return
            match=re.search(r"(?<=[.!?])\s+|\n{2,}",raw)
            if match:
                end=match.end()
            elif self.stream_spoken_chars==0 and len(raw)>=72 and re.search(r"[,;:]\s",raw[32:120]):
                # Start at a natural clause boundary instead of waiting for
                # a long first sentence. Later sentences stay together.
                clause=re.search(r"[,;:]\s",raw[32:120])
                end=32+clause.end()
            elif len(raw)>180:
                end=max(raw[:180].rfind(","),raw[:180].rfind(";"),raw[:180].rfind(":"))
                if end<70:
                    if len(raw)<230:
                        return
                    end=raw[:200].rfind(" ")
                end=end+1 if end>0 else 180
            else:
                return
            self.stream_pending=raw[end:]
            self._send_voice_phrase(raw[:end])

    @Slot(str)
    def on_stream_progress(self, piece):
        if self.closing or not self.busy:
            return
        if not self.stream_seen and self.request_started is not None:
            self.first_text_seconds=time.perf_counter()-self.request_started
            self._refresh_latency()
        self.stream_seen=True
        self.stream_preview+=piece
        now=time.monotonic()
        if now-self._last_preview_draw>=.16:
            self._last_preview_draw=now
            if self.isVisible() and not self.isMinimized():
                self.live_preview.setText(self.stream_preview[-260:])
                self.live_preview.show()
            if self.overlay.isVisible() and self.overlay.mode=="active":
                self.overlay.answer.setPlainText(self.stream_preview[-3000:])
        if self.voice_on and not self.stream_suppressed and not self.stream_capped:
            self.stream_pending+=piece
            # Open output at first real text rather than after the first sentence.
            if not self.stream_started and piece.strip():
                self._start_voice_output()
            self._drain_speech()

    def refresh_voice_controls(self):
        enabled=self.talk_enabled or (not self.is_ready and self._auto_voice_start)
        for button in self.mic_buttons:
            button.setText("PAUSE MIC" if enabled else "RESUME VOICE")
            button.setEnabled(not self.closing and not self._reviewing and not self.research_mode_active)
            button.setStyleSheet("color:#72ffc7;border:1px solid #72ffc7;" if enabled else "")
        for button in self.standby_buttons:
            button.setEnabled(not self.closing and not self._reviewing and not self.research_mode_active)
            button.setStyleSheet("color:#91b9ff;border:1px solid #91b9ff;" if self.wake_standby else "")
        if hasattr(self,"research_button"):
            self.research_button.setEnabled(self.is_ready and not self.busy and not self.closing and not self._reviewing and not self.research_mode_active)
        self.refresh_context_controls()
        self._sync_tray()
        self._sync_island()

    def _create_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray_icon=QSystemTrayIcon(self)
        self.tray_menu=QMenu(self)
        self.tray_menu.addAction("Open INTEL",self.restore_from_overlay)
        self.tray_menu.addAction("Background standby (mic on)",self.enter_background_standby)
        self.tray_menu.addAction("Voice Mode",self._tray_activate_voice)
        self.tray_menu.addAction("Pause microphone",self._tray_mic_off)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Exit INTEL",self.request_exit)
        self.tray_icon.setContextMenu(self.tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.messageClicked.connect(self.restore_from_overlay)
        self._sync_tray()
        self.tray_icon.show()

    def _make_tray_icon(self,kind):
        cached=self._tray_icon_cache.get(kind)
        if cached is not None:
            return cached
        pix=QPixmap(64,64)
        pix.fill(Qt.GlobalColor.transparent)
        p=QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=QColor({"off":"#8496aa","standby":"#91b9ff",
                      "listening":"#72ffc7","working":"#b29aff",
                      "boot":"#fbbf24"}.get(kind,"#91b9ff"))
        p.setBrush(QColor("#0b1927"))
        p.setPen(QPen(color,4))
        p.drawEllipse(5,5,54,54)
        p.setPen(QPen(color,2))
        p.drawEllipse(15,5,34,54)
        p.drawLine(7,32,57,32)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawEllipse(25,25,14,14)
        p.end()
        icon=QIcon(pix)
        self._tray_icon_cache[kind]=icon
        return icon

    def _sync_tray(self):
        if self.tray_icon is None:
            return
        if self.closing:
            kind,detail="off","Exiting · microphone stopping"
        elif not self.talk_enabled:
            if self.voice_engine.mode=="record":
                kind,detail="off","Microphone stopping"
            else:
                kind,detail=("boot","Starting · microphone off") if not self.is_ready else ("off","Microphone paused")
        elif self._reviewing:
            kind,detail="working","Awaiting approval · microphone paused"
        elif self.voice_stage=="LISTENING" or (self.voice_engine.mode=="record" and not self.voice_stage):
            if self.wake_standby:
                kind,detail="standby","Wake standby · microphone on · Say Hey Intel"
            else:
                kind,detail="listening","Voice Mode · microphone on"
        elif self.busy or self.voice_stage or self.voice_engine.mode=="speak":
            kind,detail="working","Working · microphone paused"
        elif self.wake_standby:
            kind,detail="standby","Wake standby · microphone preparing"
        else:
            kind,detail="listening","Voice Mode · microphone preparing"
        self.tray_icon.setToolTip("INTEL | "+detail)
        if self._tray_icon_state!=kind:
            self.tray_icon.setIcon(self._make_tray_icon(kind))
            self._tray_icon_state=kind

    def _on_tray_activated(self,reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_from_overlay()

    def _tray_activate_voice(self):
        if self.closing or self.research_mode_active:
            return
        self.show_wake_window()
        self.set_interaction_mode(True,standby=False)

    def _tray_mic_off(self):
        self._background_requested=False
        self.end_talk("Microphone paused · select Resume Voice to listen again.")
        self._sync_tray()

    def _hide_to_tray(self):
        # Never remove the UI if the system has no accessible tray.
        if self.tray_icon is None or not self.tray_icon.isVisible() or not QSystemTrayIcon.isSystemTrayAvailable():
            self.restore_from_overlay()
            self.voice_info.setText("System tray unavailable · INTEL remains visible.")
            return False
        self._tray_resident=True
        self.in_tray=True
        QApplication.instance().setQuitOnLastWindowClosed(False)
        if self.window_animation:
            self.window_animation.stop()
        self.setWindowOpacity(1.0)
        self.overlay.animation.stop()
        self.hide()
        self._sync_island()
        self.overlay.present()
        self._sync_tray()
        return True

    def start_background(self):
        """Explicitly requested by --background, never an implicit autostart."""
        if self.closing:
            return
        self._background_requested=True
        self._hide_to_tray()
        if self.is_ready:
            self.enter_background_standby()

    def enter_background_standby(self):
        if self.closing or self.research_mode_active:
            return
        if not self.is_ready:
            self._background_requested=True
            self._hide_to_tray()
            return
        self._background_requested=False
        if not self.voice_engine.mic_ready() or not self.voice_engine.speech_ready():
            self.restore_from_overlay()
            self.show_voice_setup()
            return
        # Going to sleep also disables opt-in screen capture and cancels an
        # unconfirmed file selection. No hidden screen access during standby.
        if self.screen_context:
            self.toggle_screen_context()
        if self.edit_path:
            self.edit_path=None
        if self.busy:
            self.stream_suppressed=True
        self.set_interaction_mode(True,standby=True)
        if self.talk_enabled and self.wake_standby:
            hidden=self._hide_to_tray()
            self.set_state("WAKE STANDBY" if not self.busy else "PROCESSING")
            self.voice_info.setText("Wake standby · say Hey Intel" if hidden
                                    else "Visible wake standby · system tray unavailable")

    def show_wake_window(self):
        """Reveal the ambient globe; the hidden main window stays minimized."""
        if self.closing:
            return
        if not self.in_tray:
            if not self.isVisible():
                self.setWindowOpacity(1.0)
                self.show()
            return
        self.in_tray=False
        self.setWindowOpacity(1.0)
        self.showMinimized()
        self._sync_island()
        self.overlay.present()
        self._sync_tray()

    def request_exit(self):
        if self.research_mode_active and self.research_dialog is not None:
            if self.research_dialog.running or self.research_dialog.rendering:
                self.research_dialog.close()
                return
            self.research_dialog.close()
        # Explicit, graceful process termination. Never power off Windows.
        self._background_requested=False
        self._exit_requested=True
        self.close()

    def show_voice_setup(self):
        QMessageBox.information(self if not self.isMinimized() else self.overlay,
            "INTEL voice setup",
            "Close INTEL and run these commands in its Python environment if needed:\n\n"
            "Speech recognition: python ui.py --setup-whisper\n"
            "Spoken replies: python ui.py --setup-natural-voice\n"
            "Alternative Piper reply engine: python ui.py --setup-voice\n\n"
            "One-time internet downloads. Audio processing runs locally.")

    def set_interaction_mode(self, voice, standby=False):
        if self.closing or (voice and self.research_mode_active):
            return
        if voice:
            self._auto_voice_start=True
        if not voice:
            self.end_talk("Microphone paused · select Resume Voice to listen again.")
            return
        if not self.voice_engine.mic_ready() or not self.voice_engine.speech_ready():
            self.end_talk("Voice setup required · microphone remains paused.")
            self.show_voice_setup()
            return
        changed=self.talk_enabled and self.wake_standby!=standby
        self.wake_standby=bool(standby)
        if changed and (self.voice_stage or self.voice_engine.mode):
            # Do not reuse a phrase recorded under the preceding mode.
            self.pending_voice_text=""
            self.discard_voice_turn=True
            self.voice_engine.stop()
            self.voice_engine.finish_stream()
        if self.talk_enabled:
            self.refresh_voice_controls()
            if changed or (not self.voice_stage and not self.busy):
                self.start_talk_turn()
            return
        self.voice_on = True
        self.talk_enabled = True
        self.empty_talk_turns = 0
        self.pending_voice_text = ""
        if self.busy:
            self.stream_suppressed = True
        self.voice_info.setText("Wake standby · preparing microphone" if self.wake_standby
                                else "Voice Mode · waiting for INTEL to be ready")
        self.set_controls(False)
        self.start_talk_turn()

    @staticmethod
    def _wake_remainder(text):
        match=re.match(r"^\s*hey[\s,]+intel\b[\s,.:!?–—-]*",text,re.I)
        return text[match.end():].strip() if match else None

    @staticmethod
    def _standby_phrase(text):
        normalized=re.sub(r"[^a-z ]","",text.lower()).strip()
        return normalized in ("shutdown","shut down","shutdown intel","shut down intel",
                              "intel shutdown","intel shut down","sleep","sleep mode",
                              "go to sleep","go to sleep intel","intel go to sleep",
                              "enter standby","wake standby","standby","go to standby",
                              "wait for hey intel","wake word on","background mode",
                              "end conversation","intel end conversation","stop conversation",
                              "stop talking","end talk","goodbye intel","stop")

    @staticmethod
    def _exit_phrase(text):
        normalized=re.sub(r"[^a-z ]","",text.lower()).strip()
        return normalized in ("exit intel","quit intel","close intel completely",
                              "terminate intel","turn off intel completely",
                              "intel exit","intel quit")

    def start_talk_turn(self):
        if not self.talk_enabled or self.closing:
            return
        if self.voice_engine.warming:
            self.voice_info.setText("Voice Mode · warming local voice and recognition models")
            self.talk_timer.start(150)
            return
        if self.busy or self._reviewing or self.voice_stage or self.voice_engine.mode or not self.is_ready:
            # A pending worker or a cancelled capture must fully finish first.
            # Re-arm the timer, rather than silently losing the next turn.
            self.talk_timer.start(200)
            return
        self.pending_voice_text = ""
        self.automatic_capture = True
        self.discard_voice_turn = False
        self.voice_destination = "overlay" if self.isMinimized() else "main"
        if self.voice_engine.record(continuous=True):
            self.on_voice_phase("LISTENING")
        else:
            self.automatic_capture = False
            if self.voice_engine.mic_ready():
                self.talk_timer.start(250)
            else:
                self.end_talk("Microphone unavailable. Run python ui.py --setup-whisper.")

    def end_talk(self, message="Microphone paused · select Resume Voice to listen again."):
        self._auto_voice_start=False
        self._background_requested=False
        self.talk_enabled = False
        self.wake_standby = False
        self.voice_on = False
        self.pending_voice_text = ""
        self.talk_timer.stop()
        self.stream_suppressed = True
        if self.voice_stage or self.voice_engine.mode:
            # Suppress late callbacks from the cancelled capture/playback until
            # its finished signal; a rapid mode switch cannot submit stale audio.
            self.discard_voice_turn = True
            self.voice_engine.stop()
            self.voice_engine.finish_stream()
        self.voice_info.setText(message)
        if not self.busy:
            self.set_state("MIC PAUSED" if self.is_ready else "BOOTING")
        if self.isMinimized() and self.overlay.expanded:
            self.overlay.answer.setPlainText(message)
        self.set_controls(self.is_ready and not self.busy and not self.voice_stage)

    @Slot()
    def on_talk_timeout(self):
        # Rotate the capture buffer without leaving Voice Mode.
        if self.talk_enabled and not self.discard_voice_turn:
            self.voice_info.setText("Wake standby · microphone on · say Hey Intel" if self.wake_standby
                                    else "Voice Mode · still listening")

    @staticmethod
    def _stop_phrase(text):
        normalized = re.sub(r"[^a-z ]","", text.lower()).strip()
        return normalized in {"stop listening","turn off microphone","turn off the microphone",
            "intel stop listening","microphone off","disable wake word","wake word off",
            "stop listening intel","turn off wake word","pause microphone","mute microphone"}

    @staticmethod
    def _needs_review(text):
        # Convenience safeguard, not a sandbox. The existing backend can
        # route system actions itself; pause on recognizable action requests.
        return bool(re.search(r"\b(open|launch|start|close|quit|exit|shutdown|restart|"
            r"reboot|delete|remove|clear|erase|format|install|uninstall|run|execute|"
            r"enable|disable|turn off|turn on|change|set|send|post|publish|purchase|"
            r"buy|pay|download|upload|move|rename|save|edit|screen|screenshot|"
            r"system command|password|memory|terminal|powershell|command prompt)\b",
            text, re.I))

    def _resume_voice(self,delay=140):
        if self.talk_enabled and not self.closing and not self.busy and not self._reviewing:
            self.talk_timer.start(delay)

    def _speak_local_status(self,message):
        if self.closing or not self.talk_enabled:
            return
        self._reset_stream()
        self.task_depth_label.setText("LOCAL")
        self.task_depth_label.setToolTip("Local voice control; no language model needed.")
        if self.voice_on and self.voice_engine.speak(message):
            self.on_voice_phase("PREPARING VOICE")
        else:
            self._resume_voice()

    def _review_transcript(self,text):
        # Explicit manual approval of the exact recognized command; never
        # send an unreviewed action or record speech during the dialog.
        self._reviewing=True
        self.talk_timer.stop()
        self.set_controls(False)
        self.set_state("AWAITING APPROVAL")
        self.voice_info.setText("Review the recognized action. Microphone paused.")
        if self.in_tray:
            self.restore_from_overlay()
        parent=self.overlay if self.isMinimized() and self.overlay.isVisible() else self
        dialog=QMessageBox(parent)
        dialog.setWindowTitle("Confirm recognized action")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("INTEL heard: "+text)
        dialog.setInformativeText("Approve only if this is the action you intended. No typing is needed.")
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        accepted=dialog.exec()==QMessageBox.StandardButton.Yes
        self._reviewing=False
        if self.closing:
            return
        self.set_state("ONLINE" if self.talk_enabled else "MIC PAUSED")
        self.set_controls(True)
        if accepted and self.talk_enabled:
            self.voice_info.setText("Approved · processing")
            self.send_command(text)
        else:
            self.voice_info.setText("Action cancelled.")
            self._resume_voice()

    def _handle_voice_context(self,text):
        normalized=re.sub(r"[^a-z ]","",text.lower()).strip()
        screen_on=normalized in ("enable screen context","turn on screen context",
            "enable screen access","screen on","read my screen","look at my screen")
        screen_off=normalized in ("disable screen context","turn off screen context",
            "screen off","disable screen access","stop reading screen")
        edit=normalized in ("edit file","choose file","select file to edit",
            "choose a file to edit","cancel edit")
        if not (screen_on or screen_off or edit):
            return False
        self.talk_timer.stop()
        self._reviewing=True
        try:
            if screen_on and not self.screen_context:
                self.toggle_screen_context()
            elif screen_off and self.screen_context:
                self.toggle_screen_context()
            elif edit:
                if normalized=="cancel edit" and not self.edit_path:
                    self.voice_info.setText("No file edit is pending.")
                else:
                    self.choose_edit_file()
        finally:
            self._reviewing=False
        self.refresh_voice_controls()
        self._resume_voice()
        return True

    @Slot(float, object)
    def on_audio_level(self, level, spectrum):
        if self.closing:
            return
        self.core.set_audio_level(level, spectrum)
        self.overlay.core.set_audio_level(level, spectrum)

    @Slot(str)
    def on_voice_phase(self, phase):
        if self.closing or self.discard_voice_turn or not self.talk_enabled:
            return
        # A delayed LISTENING signal must not undo a requested stop.
        if phase == "LISTENING" and self.voice_stage == "TRANSCRIBING":
            return
        self.voice_stage = phase
        if phase=="RESPONDING" and self.request_started is not None and self.first_audio_seconds is None:
            # Use the audio worker's first successful write, not an estimated
            # or manufactured response time. Driver/DAC latency is additional.
            at=self.voice_engine.first_pcm_at or time.perf_counter()
            self.first_audio_seconds=max(0.,at-self.request_started)
            self._refresh_latency()
        self.set_state("WAKE STANDBY" if self.wake_standby and phase in ("LISTENING","TRANSCRIBING") else phase)
        self.set_controls(False)
        if self.wake_standby and phase in ("LISTENING","TRANSCRIBING"):
            self.voice_info.setText("Wake standby · microphone on · say Hey Intel")
            return
        if hasattr(self, "voice_info"):
            self.voice_info.setText({
                "LISTENING": "Voice Mode · listening, speak naturally and pause briefly",
                "TRANSCRIBING": "Recognizing speech with local Whisper…",
                "PREPARING VOICE": "Preparing local neural voice…",
                "RESPONDING": "Speaking · microphone resumes automatically after reply"
            }.get(phase, phase))
        self.refresh_voice_controls()

    @Slot(str)
    def on_mic_activity(self,message):
        if not self.closing and not self.discard_voice_turn and self.talk_enabled and self.voice_stage in ("LISTENING","TRANSCRIBING"):
            display=("Wake standby · microphone on · say Hey Intel" if self.wake_standby else message)
            self.voice_info.setText(display)
            if self.isMinimized() and self.overlay.expanded:
                self.overlay.answer.setPlainText(display)

    @Slot(str)
    def on_voice_transcript(self, transcript):
        if self.closing or self.discard_voice_turn or not self.talk_enabled:
            return
        self.pending_voice_text = transcript.strip()

    @Slot()
    def on_voice_finished(self):
        if self.closing:
            return
        was_auto = self.automatic_capture
        cancelled = self.discard_voice_turn
        self.discard_voice_turn = False
        self.automatic_capture = False
        self.voice_stage = ""
        self.on_audio_level(0., [0.]*24)
        text = self.pending_voice_text
        self.pending_voice_text = ""
        if self.busy:
            self.stream_suppressed = True
            self.set_state("PROCESSING")
            self.set_controls(False)
            if self.talk_enabled:
                self.talk_timer.start(200)
            return
        self.set_state(("WAKE STANDBY" if self.wake_standby else "ONLINE") if self.is_ready else "ERROR")
        self.set_controls(self.is_ready)
        if not self.talk_enabled:
            self.set_state("MIC PAUSED" if self.is_ready else "ERROR")
            return
        if was_auto and text and not cancelled:
            self.empty_talk_turns = 0
            if self._stop_phrase(text):
                self.end_talk()
                return
            wake_tail=self._wake_remainder(text)
            if self.wake_standby:
                if wake_tail is None:
                    # No matching activation: discard before chat or backend.
                    self.set_state("WAKE STANDBY")
                    self.voice_info.setText("Wake standby · microphone on · say Hey Intel")
                    self.talk_timer.start(100)
                    return
                self.wake_standby=False
                self.show_wake_window()
                self._sync_tray()
                self.voice_info.setText("Activated · speak your request")
                if not wake_tail:
                    self.talk_timer.start(100)
                    return
                text=wake_tail
            elif wake_tail is not None:
                if not wake_tail:
                    self.voice_info.setText("Voice Mode · ready for your request")
                    self.talk_timer.start(100)
                    return
                text=wake_tail
            if self._stop_phrase(text):
                self.end_talk()
                return
            if self._exit_phrase(text):
                self.request_exit()
                return
            if self._standby_phrase(text):
                self.enter_background_standby()
                return
            if self._handle_voice_context(text):
                return
            check_text=text
            if self.screen_context:
                check_text=re.sub(r"\bscreen\b","display",check_text,flags=re.I)
            if not self.edit_path and self._needs_review(check_text):
                self._review_transcript(text)
                return
            self.voice_info.setText("Thinking · microphone paused")
            self.send_command(text)
            return
        if was_auto and not cancelled:
            self.empty_talk_turns += 1
            self.voice_info.setText("Wake standby · microphone on · say Hey Intel" if self.wake_standby
                                    else "Voice Mode · listening again; no clear words recognized")
            # No inactivity/no-speech exit. A short backoff avoids tight loops.
            self.talk_timer.start(180 if self.empty_talk_turns < 3 else 400)
        else:
            self.voice_info.setText("Wake standby · microphone resuming" if self.wake_standby
                                    else "Voice Mode · microphone resuming…")
            # Allow speaker buffers to drain before reopening the microphone.
            self.talk_timer.start(140)

    @Slot(str)
    def on_voice_error(self, message):
        if self.closing or self.discard_voice_turn:
            return
        self.add_message("SYSTEM", "Voice error: " + message)
        self.voice_stage = "ERROR"
        self.end_talk("Voice error · microphone paused. Review the transcript, then resume voice.")
        if self.in_tray and self.tray_icon is not None:
            self.tray_icon.showMessage("INTEL microphone stopped",
                "Voice error. Open INTEL from the tray to review it.")

    @Slot(str,int,int)
    def on_internet_progress(self,stage,lower,upper):
        if self.closing or not self.busy:
            return
        if stage in ("searching","weather"):
            self.web_request=True
            self.internet_started_at=time.monotonic()
            self.internet_eta=(lower,upper)
            self.internet_kind=stage
            self.internet_timer.start()
            if stage=="searching":
                self.task_depth_label.setText("DEEP · WEB")
                self.task_depth_label.setToolTip("Retrieved web evidence is synthesized by the 4B model.")
                self.model_value_label.setText("DEEP · 4B")
                spoken="Searching on the internet."
            else:
                self.task_depth_label.setText("LIVE DATA")
                self.task_depth_label.setToolTip("Direct weather API retrieval, no answer model.")
                self.model_value_label.setText("LOCAL · API")
                spoken="Retrieving live weather."
            self.set_state("SEARCHING INTERNET")
            self.voice_info.setText(f"{spoken} Estimated answer: {lower}–{upper} s (rough).")
            if self.isMinimized():
                self.overlay.answer.setPlainText(self.voice_info.text())
            # Speak only when Voice Mode is selected, using the already open
            # ordered output stream. Never send the announcement to the LLM.
            if self.voice_on and not self.stream_suppressed and self._start_voice_output(waiting=True):
                self.voice_engine.feed_status(spoken)
                self.voice_engine.feed_status(f"Estimated response in {lower} to {upper} seconds.")
        elif stage=="analyzing":
            self.set_state("ANALYZING SOURCES")
            self.voice_info.setText("Search results received · evaluating evidence with 4B.")
            if self.isMinimized():
                self.overlay.answer.setPlainText(self.voice_info.text())
        elif stage in ("complete","failed"):
            self.internet_timer.stop()
            self.internet_eta=None
            if stage=="failed":
                self.voice_info.setText("Internet request could not be completed.")
            # The normal response slot displays and speaks the actual result.

    def _check_internet_eta(self):
        if self.closing or not self.busy or self.internet_eta is None or self.internet_started_at is None:
            self.internet_timer.stop()
            return
        if time.monotonic()-self.internet_started_at>self.internet_eta[1]:
            self.voice_info.setText("Internet response is taking longer than estimated · still working.")
            if self.isMinimized():
                self.overlay.answer.setPlainText(self.voice_info.text())
            self.internet_timer.stop()

    @Slot(str,str)
    def on_route_selected(self,depth,reason):
        if self.closing:
            return
        self.task_depth_label.setText(depth)
        self.task_depth_label.setToolTip(reason)
        if depth=="LOCAL":
            self.model_value_label.setText("LOCAL · TOOL")
        if self.busy and self.talk_enabled:
            self.voice_info.setText({
                "QUICK":"Quick response · 1.7B",
                "STANDARD":"Working through the task · 4B",
                "DEEP":"Evaluating the complex task · 4B"
            }.get(depth,reason))

    def initialize_backend(self):

        self.thread = QThread(self)

        self.worker = IntelWorker()

        self.worker.moveToThread(
            self.thread
        )

        self.thread.started.connect(
            self.worker.initialize
        )

        self.worker.ready.connect(
            self.on_ready
        )

        self.worker.response.connect(self.on_response)
        self.worker.progress.connect(self.on_stream_progress)
        self.worker.model_selected.connect(self.model_value_label.setText)
        self.worker.route_selected.connect(self.on_route_selected)
        self.worker.internet_progress.connect(self.on_internet_progress)
        self.worker.sources_ready.connect(self.on_research_sources)
        self.worker.memory_stats.connect(self.overlay.set_memory_stats)
        self.memory_stats_request.connect(self.worker.collect_memory_stats)
        self.worker.edit_proposed.connect(self.on_edit_proposed)
        self.worker.deep_research_progress.connect(self.update_deep_research)
        self.worker.deep_research_result.connect(self.complete_deep_research)
        self.worker.deep_research_failed.connect(self.fail_deep_research)
        self.worker.deep_research_cancelled.connect(self.cancel_deep_research)
        self.deep_research_request.connect(self.worker.process_deep_research)
        self.edit_request.connect(self.worker.propose_edit)

        self.worker.error.connect(
            self.on_error
        )

        self.request.connect(
            self.worker.process
        )

        self.screen_request.connect(
            self.worker.process_screen
        )

        self.shutdown_requested.connect(
            self.worker.shutdown
        )

        self.worker.stopped.connect(
            self.thread.quit
        )

        self.thread.finished.connect(
            self.worker.deleteLater
        )

        self.thread.finished.connect(
            self.close
        )

        self.thread.start()

    # ======================================
    # BACKEND READY
    # ======================================

    @Slot()
    def on_ready(self):

        if self.closing:

            return

        self.is_ready = True
        self.voice_engine.warm_up()

        self.set_state(
            "ONLINE"
        )

        self.set_controls(
            True
        )

        self.add_message(
            "INTEL",
            "All systems operational.\n"
            "Awaiting your instructions."
        )

        if self._background_requested:
            self.enter_background_standby()
        elif self.talk_enabled:
            self.start_talk_turn()
        elif self._auto_voice_start:
            self.set_interaction_mode(True,standby=False)
        else:
            self.set_state("MIC PAUSED")
            self.voice_info.setText("Microphone paused · select Resume Voice.")

    # ======================================
    # CHAT MESSAGE RENDERING
    # ======================================

    def add_message(
        self,
        speaker,
        message
    ):

        self.chat.add_message(
            speaker,
            message
        )

    # ======================================
    # NORMAL AI REQUEST
    # ======================================

    def send_command(self, command):
        if self.research_mode_active:return
        if not self.is_ready or self.busy or self._reviewing or self.voice_stage or self.closing:
            return
        command=command.strip()
        if not command:
            return
        self.request_conversational=True
        voice_cmd=command.lower().strip().rstrip(".?!")
        if not self.edit_path and self._exit_phrase(command):
            self.request_exit()
            return
        if not self.edit_path and self._stop_phrase(command):
            self.end_talk("Microphone paused · select Resume Voice to listen again.")
            return
        if not self.edit_path and self._standby_phrase(command):
            self.enter_background_standby()
            return
        if not self.edit_path and voice_cmd in ("thinking effects on","thinking effects off"):
            self.voice_engine.thinking_cues=voice_cmd.endswith("on")
            msg="Thinking effects "+("enabled." if self.voice_engine.thinking_cues else "disabled.")
            self.add_message("INTEL",msg)
            self.voice_info.setText(msg)
            self._speak_local_status(msg)
            return
        if not self.edit_path and not self.screen_context and voice_cmd in ("fast voice","natural voice","voice status"):
            if voice_cmd=="voice status":
                voice=self.voice_engine._voice
                message=("Preferred voice: "+self.voice_engine._voice_preference+
                         "; active: "+(voice[0] if voice else "not loaded"))
            else:
                message=self.voice_engine.select_voice(voice_cmd.split()[0])
            self.add_message("INTEL",message)
            self.overlay.answer.setPlainText(message)
            self.voice_info.setText(message)
            self._speak_local_status(message)
            return
        self._reset_stream()
        if self.edit_path is not None:
            self.voice_info.setText("Preparing edit proposal · microphone paused until review.")
            path=self.edit_path
            self.edit_path=None
            self.busy=True
            self.add_message("YOU",f"[Edit {path.name}] {command}")
            self.set_controls(False)
            self.set_state("PROCESSING")
            self.task_depth_label.setText("DEEP")
            self.task_depth_label.setToolTip("Reviewed file edit uses the 4B model.")
            self.edit_request.emit(str(path),command)
            return
        if self.screen_context:
            if not self.isMinimized():
                self.showMinimized()
            self._screen_from_context=True
            self.handle_overlay_request(command,True)
            return
        self.busy=True
        self.add_message("YOU",command)
        self.set_controls(False)
        self.set_state("PROCESSING")
        # Start the existing audio pipeline while the router/model is working;
        # its quiet waiting cue cannot block text generation or use TTS.
        if self.voice_on:
            self._start_voice_output(waiting=True)
        self.request.emit(command,self.request_conversational)

    # ======================================
    # RESPONSE RECEIVED
    # ======================================

    @Slot(str, float)
    def on_response(
        self,
        answer,
        elapsed
    ):

        if self.closing:

            return

        self.busy = False
        self.internet_timer.stop()
        self.internet_eta=None
        self.live_preview.hide()
        if self.task_depth_label.text()=="Assessing":
            self.task_depth_label.setText("TOOL / DATA")

        if answer == "Conversation context cleared.":

            self.chat.clear()

        cards=self._response_sources
        self._response_sources=[]
        displayed=answer.split("\n\nSOURCES",1)[0] if cards else answer
        self.add_message("INTEL",displayed)
        if cards and hasattr(self.chat,"add_sources"):
            self.chat.add_sources(cards)

        if self.request_started is not None:
            self.response_seconds=time.perf_counter()-self.request_started
        else:
            self.response_seconds=elapsed
        if self.first_text_seconds is None:
            self.first_text_seconds=self.response_seconds
        self._refresh_latency()

        # Synchronize floating assistant

        self.overlay.show_answer(answer,elapsed,cards)

        if self.voice_on and not self.stream_suppressed:
            if not self.stream_seen:
                self.stream_pending=displayed
            self._drain_speech(final=True)
        if self.stream_started and self.voice_engine.mode == "speak":
            self.voice_engine.finish_stream()
            # The existing voice-finished slot resumes conversation.
        elif not self.stream_started and not self.stream_suppressed and self.voice_on and self.voice_engine.speak(displayed):
            self.on_voice_phase("PREPARING VOICE")
        else:
            self.set_state("RESPONSE READY")
            self.response_timer.start(1250)
            self.set_controls(True)
            if self.talk_enabled:
                self.talk_timer.start(250)

    # ======================================
    # ERROR HANDLING
    # ======================================

    @Slot(str)
    def on_error(self, message):

        if self.closing:

            return

        self.busy = False
        self.internet_timer.stop()
        self.internet_eta=None
        self.live_preview.hide()
        self.stream_suppressed=True
        if self.stream_started and self.voice_engine.mode == "speak":
            self.voice_engine.stop()
            self.voice_engine.finish_stream()
        if self.talk_enabled:
            self.end_talk("Conversation paused after a backend error.")

        self.add_message(
            "ERROR",
            message
        )

        self.overlay.show_error(
            message
        )

        self.set_state(
            "ERROR"
        )

        self.set_controls(
            self.is_ready
        )
        if not self.is_ready and self.in_tray:
            self._background_requested=False
            self.restore_from_overlay()

    # ======================================
    # CONTROL SYNCHRONIZATION
    # ======================================

    def set_controls(self,enabled):
        # There is no text-entry control. Review/context controls remain
        # gated by the existing busy and voice state.
        if hasattr(self,"overlay"):
            self.overlay.set_available(bool(enabled) and not self._reviewing)
        self.refresh_voice_controls()

    # ======================================
    # SYSTEM STATE MANAGEMENT
    # ======================================

    def finish_response_pulse(self):
        if self.is_ready and not self.busy and not self.voice_stage and not self.closing and not self._reviewing:
            self.set_state("ONLINE" if self.talk_enabled else "MIC PAUSED")

    def set_state(self, state):
        self.response_timer.stop()
        self.core.set_state(
            state
        )

        colors = {
            "ONLINE": "#7cead8",
            "LISTENING": "#72ffc7",
            "WAKE STANDBY": "#9cbfff",
            "MIC PAUSED": "#94a3b8",
            "AWAITING APPROVAL": "#fbbf24",
            "TRANSCRIBING": "#7ac9ff",
            "PREPARING VOICE": "#7edcff",
            "RESPONDING": "#63e8ff",
            "RESPONSE READY": "#b0fff0",
            "BOOTING": "#fbbf24",
            "PROCESSING": "#c3a9ff",
            "READING": "#7deed6",
            "SEARCHING INTERNET": "#8abaff",
            "ANALYZING SOURCES": "#c3a9ff",
            "ERROR": "#ffb46c",
            "SHUTTING DOWN": "#94a3b8"
        }

        color = colors.get(
            state,
            "#94a3b8"
        )

        self.status.setText("● " + state + (" · SCREEN ON" if self.screen_context else ""))

        self.status.setStyleSheet(
            f"color:{color};"
            "font-weight:600;"
        )

        self.core_status.setText(
            state
        )

        self.core_status.setStyleSheet(
            f"color:{color};"
        )

        if hasattr(self, "overlay"):

            self.overlay.set_state(state)
            if self.screen_context:
                self.overlay.status.setText(state+" · SCREEN ON")
            self.overlay.status.setStyleSheet(f"color:{color};")
        self._sync_tray()
        self._sync_island()

    # ======================================
    # AMBIENT INTELLIGENCE MODE
    # ======================================

    def changeEvent(self, event):

        super().changeEvent(event)

        if not hasattr(self, "overlay") or self.in_tray:

            return

        if (
            event.type()
            == QEvent.Type.WindowStateChange
        ):

            # Main window has been minimized

            if (
                self.isMinimized()
                and not self.closing
            ):

                if self.window_animation:

                    self.window_animation.stop()

                self.setWindowOpacity(1.0)

                self._sync_island()
                self.overlay.present()

            # Main window has been restored

            else:

                self._sync_island()
                if not self.closing:
                    self.overlay.present()

                if (
                    event.oldState()
                    & Qt.WindowState.WindowMinimized
                    and not self.closing
                ):

                    QTimer.singleShot(
                        0,
                        self.fade_in
                    )

    # ======================================
    # RESTORE MAIN WINDOW
    # ======================================

    def restore_from_overlay(self):

        if self.closing:

            return

        self.in_tray=False
        self.setWindowOpacity(1.0)

        self.setWindowState(
            self.windowState()
            & ~Qt.WindowState.WindowMinimized
        )

        self.show()

        self.raise_()

        self.activateWindow()
        self.overlay._pinned=False
        self._sync_island()
        self.overlay.present()

    # ======================================
    # FLOATING ASSISTANT REQUEST HANDLING
    # ======================================

    @Slot(str, bool)
    def handle_overlay_request(
        self,
        question,
        screen_mode
    ):

        if (
            not self.is_ready
            or self.busy
            or self.voice_stage
            or self.closing
        ):

            return

        # Ordinary conversation

        if not screen_mode:

            self.send_command(
                question
            )

            return

        # Screen analysis requires ambient mode
        if not self.screen_context:
            self._screen_from_context=False

        if not self.isMinimized():

            self.overlay.show_error(
                "Minimize INTEL before reading the screen."
            )

            return

        self._reset_stream()
        self.request_conversational=self.talk_enabled
        self.busy = True

        self.add_message(
            "YOU",
            "[Screen question] " + question
        )

        self.set_controls(
            False
        )

        self.set_state("READING")
        self.task_depth_label.setText("DEEP")
        self.task_depth_label.setToolTip("Local screen OCR / analysis uses the 4B model.")
        if self.voice_on:
            self._start_voice_output(waiting=True)

        screen = (
            self.overlay.screen()
            or QApplication.primaryScreen()
        )

        # Temporarily hide INTEL so it does
        # not capture its own floating window.

        self.overlay.animation.stop()

        self.overlay.hide()

        # Capture only after the overlay
        # disappears from the screen.

        self.pending_capture = QTimer(self)

        self.pending_capture.setSingleShot(
            True
        )

        self.pending_capture.timeout.connect(
            lambda: self.capture_screen(
                question,
                screen
            )
        )

        self.pending_capture.start(
            250
        )

    # ======================================
    # LOCAL SCREEN CAPTURE
    # ======================================

    def capture_screen(
        self,
        question,
        screen
    ):

        if self.pending_capture:

            self.pending_capture.deleteLater()

            self.pending_capture = None

        if self.closing:

            return

        if not self.isMinimized():

            self.on_error(
                "Screen capture cancelled."
            )

            return

        try:

            if screen is None:

                raise RuntimeError(
                    "No available screen found."
                )

            # Capture visible screen pixels

            screenshot = screen.grabWindow(0)

            if screenshot.isNull():

                raise RuntimeError(
                    "Unable to capture screen."
                )

            # Convert screenshot into PNG bytes
            # without saving it to disk.

            image_data = QByteArray()

            buffer = QBuffer(
                image_data
            )

            if not buffer.open(
                QIODevice.OpenModeFlag.WriteOnly
            ):

                raise RuntimeError(
                    "Unable to open image buffer."
                )

            success = screenshot.save(
                buffer,
                "PNG"
            )

            buffer.close()

            if not success:

                raise RuntimeError(
                    "Unable to encode screenshot."
                )

            self.set_state(
                "PROCESSING"
            )

            # Restore the floating assistant

            self.overlay.present()

            # Send screenshot to local worker

            self.screen_request.emit(
                question,
                bytes(image_data),
                self.request_conversational
            )

        except Exception as error:

            if self.isMinimized():

                self.overlay.present()

            self.on_error(
                str(error)
            )

    # ======================================
    # SMOOTH MAIN WINDOW OPENING
    # ======================================

    def fade_in(self):

        if (
            self.closing
            or self.isMinimized()
        ):

            return

        if self.window_animation:

            self.window_animation.stop()

            self.window_animation.deleteLater()

        start_opacity = self.windowOpacity()
        if start_opacity >= 0.99:
            start_opacity = 0.0
        self.setWindowOpacity(start_opacity)

        self.window_animation = QPropertyAnimation(
            self,
            b"windowOpacity",
            self
        )

        self.window_animation.setDuration(
            450
        )

        self.window_animation.setStartValue(
            start_opacity
        )

        self.window_animation.setEndValue(
            1.0
        )

        self.window_animation.setEasingCurve(
            QEasingCurve.Type.OutCubic
        )

        self.window_animation.start()

    # ======================================
    # GRACEFUL ANIMATED SHUTDOWN
    # ======================================

    def closeEvent(self, event):

        if self.research_mode_active and self.research_dialog is not None:
            dialog=self.research_dialog
            if dialog.running or dialog.rendering:
                dialog.close();event.ignore();return
            dialog.close()
        if (self._tray_resident and not self._exit_requested and not self.closing
                and self.tray_icon is not None and self.tray_icon.isVisible()
                and QSystemTrayIcon.isSystemTrayAvailable()):
            event.ignore()
            if self.talk_enabled:
                self.enter_background_standby()
            else:
                self._hide_to_tray()
            return
        if self.thread.isRunning():

            event.ignore()

            if not self.closing:

                self.closing = True
                self._background_requested=False
                self.wake_standby=False
                self.internet_timer.stop()
                self.screen_context = False
                self.edit_path = None
                self.talk_enabled = False
                self.talk_timer.stop()
                self.voice_engine.shutdown()

                self.set_controls(
                    False
                )

                self.set_state(
                    "SHUTTING DOWN"
                )

                if self.pending_capture:

                    self.pending_capture.stop()

                    self.pending_capture.deleteLater()

                    self.pending_capture = None

                self.overlay.dismiss()

                self.shutdown_requested.emit()

            return

        self.talk_enabled = False
        self.talk_timer.stop()
        self.voice_engine.shutdown()
        self.overlay.animation.stop()

        self.overlay.hide()
        if self.tray_icon is not None:
            self.tray_icon.hide()

        # Fade out after backend shutdown

        if (
            self.exit_animation is None
            and self.isVisible()
            and not self.isMinimized()
        ):

            event.ignore()

            if self.window_animation:

                self.window_animation.stop()

            self.exit_animation = QPropertyAnimation(
                self,
                b"windowOpacity",
                self
            )

            self.exit_animation.setDuration(
                350
            )

            self.exit_animation.setStartValue(
                self.windowOpacity()
            )

            self.exit_animation.setEndValue(
                0.0
            )

            self.exit_animation.setEasingCurve(
                QEasingCurve.Type.InOutCubic
            )

            self.exit_animation.finished.connect(
                self.close
            )

            self.exit_animation.start()

        else:

            event.accept()
            # Resident tray mode disables Qt's default quit-on-last-window.
            # Once workers have shut down, explicitly terminate the event loop.
            QTimer.singleShot(0,QApplication.instance().quit)

    # ======================================
    # INTEL VISUAL THEME
    # ======================================

    def apply_theme(self,colors=None):

        style_sheet="""
            QWidget {
                background: #090e18;
                color: #e2e8f0;
                font-family: "Segoe UI";
                font-size: 13px;
            }

            QFrame#Panel {
                background: #101a2b;
                border: 1px solid #263448;
                border-radius: 16px;
            }

            NeuralCore { background: transparent; border: none; }

            QLabel {
                background: transparent;
            }

            QLabel#Logo {
                color: #e0faff;
                font-size: 32px;
                font-weight: 700;
                
            }

            QLabel#Muted {
                color: #94a3b8;
                font-size: 11px;
            }

            QLabel#Section {
                color: #97e7e2;
                font-size: 12px;
                font-weight: 600;
            }

            QLabel#Accent {
                color: #97e7e2;
                font-size: 11px;
            }

            QLabel#Value {
                color: #e2e8f0;
                font-size: 14px;
            }



            QPushButton {
                background: #111e2c;
                border: 1px solid #293b4e;
                border-radius: 10px;
                color: #cbd5e1;
                padding: 10px 15px;
                font-weight: 600;
            }

            QPushButton:hover {
                background: #153344;
                border: 1px solid #22d3ee;
                color: #e0faff;
            }

            QPushButton:pressed {
                background: #164e63;
                color: #ffffff;
            }

            QPushButton#Send {
                background: #7cead8;
                color: #08202b;
                border: none;
                border-radius: 12px;
                padding: 0px 26px;
            }

            QPushButton#Send:hover {
                background: #b0fff0;
            }

            QPushButton#Send:pressed {
                background: #45b9bc;
            }

            QPushButton:disabled,
            QPushButton#Send:disabled {
                background: #111827;
                color: #64748b;
                border: 1px solid #1e293b;
            }

            QScrollBar:vertical {
                background: #0a111b;
                width: 7px;
                border-radius: 3px;
            }

            QScrollBar::handle:vertical {
                background: #334155;
                border-radius: 3px;
                min-height: 24px;
            }

            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {
                height: 0px;
            }

            QToolTip {
                background: #101d2c;
                color: #e2e8f0;
                border: 1px solid #334155;
                padding: 8px;
            }
        """
        if colors:
            mapping={"#090e18":"background","#101a2b":"panel","#111e2c":"card",
                     "#263448":"border","#293b4e":"border","#153344":"panel",
                     "#97e7e2":"accent","#7cead8":"accent","#0a111b":"background"}
            for original,key in mapping.items():
                value=colors.get(key,"")
                if re.fullmatch(r"#[0-9a-fA-F]{6}",value):
                    style_sheet=style_sheet.replace(original,value)
        self.setStyleSheet(style_sheet)


# ==========================================
# APPLICATION ENTRY POINT
# ==========================================

def acquire_instance_guard():
    # Per project and per local user's temp directory; no registry edits.
    key=hashlib.sha256(str(Path(__file__).resolve().parent).encode()).hexdigest()[:16]
    guard=QLockFile(str(Path(tempfile.gettempdir())/f"INTEL-{key}.lock"))
    guard.setStaleLockTime(0)
    if not guard.tryLock(0):
        QMessageBox.information(None,"INTEL already running",
            "An INTEL instance is already running (or the instance lock is busy). "
            "Open its tray icon or use Ctrl + Alt + Space.")
        return None
    return guard

def main():

    app = QApplication(sys.argv)

    app.setApplicationName(
        "INTEL"
    )

    app.setStyle(
        "Fusion"
    )

    guard=acquire_instance_guard()
    if guard is None:
        return
    try:
        window=IntelWindow()
        if "--background" in sys.argv:
            window.start_background()
        else:
            window.setWindowOpacity(0.0)
            window.show()
            window.fade_in()
        exit_code=app.exec()
    finally:
        guard.unlock()
    sys.exit(exit_code)


if __name__ == "__main__":
    if "--setup-whisper" in sys.argv:
        sys.exit(setup_whisper())
    if "--download-whisper" in sys.argv:
        sys.exit(download_whisper())
    if "--setup-voice" in sys.argv:
        sys.exit(setup_voice())
    if "--download-voice-assets" in sys.argv:
        sys.exit(download_voice_assets())
    if "--setup-natural-voice" in sys.argv:
        sys.exit(setup_natural_voice())
    if "--setup-fast-listening" in sys.argv:
        sys.exit(setup_fast_listening())
    if "--download-natural-voice" in sys.argv:
        sys.exit(download_natural_voice())
    main()
