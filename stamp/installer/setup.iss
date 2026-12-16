; B급stamp(도장 만들기) 설치 프로그램 (Inno Setup 6)
#define AppName "B급stamp"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppExe "도장만들기.exe"

[Setup]
CloseApplications=force
RestartApplications=no
AppId={{4E8A2C71-9B3D-4F6A-A1E5-2D7C9B04F3A8}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=archlab-tools
DefaultDirName={autopf}\도장만들기
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist-installer
OutputBaseFilename=Bstamp-Setup-{#AppVersion}
SetupIconFile=..\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; GroupDescription: "추가 작업:"

[Files]
Source: "..\..\dist\도장만들기\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; 예전 이름(도장 만들기) 바로가기 정리
Type: files; Name: "{autodesktop}\도장 만들기.lnk"
Type: filesandordirs; Name: "{autoprograms}\도장 만들기"
; 예전 이름(Bstamp) 바로가기 정리
Type: files; Name: "{autodesktop}\Bstamp.lnk"
Type: filesandordirs; Name: "{autoprograms}\Bstamp"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "지금 실행"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
