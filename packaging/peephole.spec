# PyInstaller spec: onedir, windowed. Build: uv run pyinstaller --noconfirm --clean packaging/peephole.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

hidden = collect_submodules("peephole") + (
    ["win32com.client", "pythoncom", "pywintypes", "win32job", "win32api", "win32con", "win32event"]
    + ["sounddevice", "_sounddevice_data", "keyring.backends.Windows", "win32ctypes.core"]
    + collect_submodules("google.auth")
    + collect_submodules("google_auth_oauthlib")
    + collect_submodules("requests_oauthlib")
)
datas = collect_data_files("cv2", includes=["data/*.xml"]) + collect_data_files("_sounddevice_data")

# Unused Qt modules: Peephole only needs Core/Gui/Widgets.
qt_unused = [
    "QtWebEngineCore", "QtWebEngineWidgets", "QtWebEngineQuick", "QtWebChannel", "QtWebView",
    "Qt3DCore", "Qt3DRender", "Qt3DInput", "Qt3DLogic", "Qt3DAnimation", "Qt3DExtras",
    "QtQml", "QtQuick", "QtQuickWidgets", "QtQuick3D", "QtQuickControls2", "QtDesigner",
    "QtCharts", "QtDataVisualization", "QtGraphs", "QtPdf", "QtPdfWidgets", "QtSql", "QtTest",
    "QtMultimedia", "QtMultimediaWidgets", "QtBluetooth", "QtNfc", "QtSensors", "QtSerialPort",
    "QtPositioning", "QtLocation", "QtRemoteObjects", "QtScxml", "QtSpatialAudio", "QtHelp",
]  # fmt: skip
excludes = [f"PySide6.{m}" for m in qt_unused] + ["tkinter", "matplotlib", "scipy", "pytest"]

a = Analysis(
    [str(ROOT / "launch.pyw")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hidden,
    excludes=excludes,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Peephole",
    console=False,
    icon=str(ROOT / "packaging" / "peephole.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="Peephole")
