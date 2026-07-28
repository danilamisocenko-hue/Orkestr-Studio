; Inno Setup — установщик standalone-приложения «Оркестр Studio».
; Собирается автоматически в GitHub Actions (пакует dist\Orkestr в Orkestr-Setup.exe).

#define AppName "Оркестр Studio"
#define AppVer "1.0.0"
#define Slug "Orkestr"

[Setup]
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=Orkestr
DefaultDirName={autopf}\{#Slug}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=Orkestr-Setup
SetupIconFile=studio\Orkestr.ico
UninstallDisplayIcon={app}\Orkestr.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "dist\Orkestr\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}";       Filename: "{app}\Orkestr.exe"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\Orkestr.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Orkestr.exe"; Description: "Запустить {#AppName}"; Flags: postinstall nowait skipifsilent
