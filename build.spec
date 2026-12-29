# PyInstaller build description.
#
# One folder, not one file: the models are hundreds of megabytes and are found
# by path next to the program. A one-file build unpacks itself into a temporary
# directory on every launch, which would both hide the models and copy that
# weight around at every start.
#
# Deliberately NOT bundled: credentials.json and settings.local.json. The first
# is a private key, the second holds a link to a private Drive folder - neither
# belongs in something handed to other people.

from PyInstaller.utils.hooks import collect_dynamic_libs

block_cipher = None

datas = [
    ("app.ico", "."),
]

# sherpa-onnx ships its own onnxruntime; PyInstaller finds the Python package
# but not always every .dll beside it.
binaries = collect_dynamic_libs("sherpa_onnx")

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "googleapiclient.discovery",
        "google.auth.transport.requests",
    ],
    hookspath=[],
    runtime_hooks=[],
    # 102 MB of cached API descriptions the program never reads; without this
    # the build is bigger than everything else in it put together.
    excludes=["googleapiclient.discovery_cache", "matplotlib", "PIL", "pytest",
              "setuptools", "pip", "tkinter", "_tkinter"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
# 598 cached API descriptions, 102 MB, for services this program never calls -
# it only ever touches Docs and Drive, and those it fetches over the network.
# The hook collects the whole folder as data, so excluding the import is not
# enough and it has to be filtered out here.
a.datas = [entry for entry in a.datas
           if "discovery_cache" not in entry[0].replace("\\", "/")]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Протокол собрания",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # No console window: this is the whole point of the packaged build.
    console=False,
    icon="app.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="Протокол собрания",
)
