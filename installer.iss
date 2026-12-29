; Установщик «Протокола собрания».
;
; Ставится в папку пользователя, а не в Program Files: программа пишет рядом с
; собой — записи встреч, модели, словарь, настройки — и из Program Files для
; этого потребовались бы права администратора при каждом запуске.
;
; Модель распознавания (310 МБ) сюда не кладётся: её скачивает сама программа
; при первом запуске. Иначе установщик весил бы под полгигабайта, а большинству
; он нужен один раз.

#define AppName "Протокол собрания"
#define AppVersion "4.0.0"
#define AppExe "Протокол собрания.exe"

; Два варианта из одного набора файлов:
;   ISCC installer.iss         — универсальный: без профилей и истории;
;   ISCC /DSC installer.iss    — то же, но первым профилем стоит «СЦ ВШЭКН»
;                                (файл presets\sc.profile.json кладётся рядом с
;                                программой и читается при первом запуске).
;   ISCC /DFULL installer.iss  — полная установка: модели распознавания (344 МБ)
;                                лежат внутри, интернет не нужен совсем. Можно
;                                сочетать: ISCC /DSC /DFULL installer.iss
#ifdef FULL
  #define Suffix "полная установка"
#else
  #define Suffix "установка"
#endif
#ifdef SC
  #define OutName "Протокол собрания (СЦ ВШЭКН) — " + Suffix
#else
  #define OutName "Протокол собрания — " + Suffix
#endif

[Setup]
AppName={#AppName}
AppVersion={#AppVersion}
; Без личного имени: установщик раздаётся другим людям, и имя ведущего у
; каждого своё — оно задаётся в самой программе.
AppPublisher=Авто протокол
DefaultDirName={localappdata}\Programs\Протокол собрания
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=Protokol-sobraniya-4.0.0-setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"

[Files]
; Excludes — не «на всякий случай»: если программу запускали из dist, рядом с
; ней уже лежат скачанная модель и сделанные записи, и без этой строки они
; молча уедут в установщик (проверено: он вырос со 100 МБ до 215 МБ).
Source: "dist\Протокол собрания\*"; DestDir: "{app}"; \
    Excludes: "models\*,sessions\*,profiles\*,profiles_export\*,log.txt,credentials.json,client_secret.json,token.json,settings.local.json,llm_config.json,glossary.txt,preset_profile.json,russian_trusted_root_ca.crt"; \
    Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef FULL
; Модели из папки проекта: только распознавание и разделение голосов, ничего
; другого в models\ не бывает.
Source: "models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifdef SC
Source: "presets\sc.profile.json"; DestDir: "{app}"; DestName: "preset_profile.json"; Flags: ignoreversion
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Папка с записями"; Filename: "{app}\sessions"
Name: "{group}\Удалить {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Запустить {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Скачанные модели - их ставил не установщик, но и оставлять 340 МБ мусора
; после удаления нельзя.
Type: filesandordirs; Name: "{app}\models"
Type: files; Name: "{app}\log.txt"
; Записи встреч НЕ удаляем: это единственное, что человек не сможет вернуть.
