# PyInstaller spec for the Windows build. Run from the repo root:
#   pyinstaller packaging/humalong.spec --noconfirm
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = SPECPATH + "/.."

datas = [(ROOT + "/icon.ico", ".")]
for pkg in ("faster_whisper",          # Silero VAD model
            "pykakasi", "pypinyin", "anyascii", "indic_transliteration", "korean_romanizer",
            "imageio_ffmpeg",          # ffmpeg.exe for decoding songs
            "soundcard"):              # its Windows audio API headers (read at import)
    datas += collect_data_files(pkg)

binaries = collect_dynamic_libs("ctranslate2")

hiddenimports = (collect_submodules("winrt.windows.media.control")
                 + collect_submodules("winrt.windows.foundation")
                 + ["winrt.windows.foundation.collections", "winrt.windows.storage.streams",
                    "transcriber", "nowplaying", "gpu_pack", "updater", "listen", "live", "align", "live_modes", "visualizer", "_cffi_backend"])

a = Analysis(
    [ROOT + "/app.py"],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtQuick", "PySide6.QtQml",
              "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
              "PySide6.QtDesigner", "PySide6.QtSql", "PySide6.QtTest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="HumAlong",
    icon=ROOT + "/icon.ico",
    console=False,
    version=ROOT + "/packaging/version_info.txt",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="HumAlong", upx=False)
