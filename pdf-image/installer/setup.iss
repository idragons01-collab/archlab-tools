; B급PDF 설치 프로그램 (Inno Setup 6)
#define AppName "B급PDF"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppExe "PDF이미지변환기.exe"

[Setup]
CloseApplications=force
RestartApplications=no
AppId={{7C1B8F2E-5A44-4E1B-9C1F-3D2A6B0E9A11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=archlab-tools
DefaultDirName={autopf}\PDF이미지변환기
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist-installer
OutputBaseFilename=PDF-Image-Converter-Setup-{#AppVersion}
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
Name: "sendto"; Description: "파일 오른쪽 클릭 [보내기] 메뉴에 추가"; GroupDescription: "추가 작업:"

[Files]
Source: "..\..\dist\PDF이미지변환기\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; 예전 이름(PDF·이미지 변환기) 바로가기 정리
Type: files; Name: "{autodesktop}\PDF·이미지 변환기.lnk"
Type: files; Name: "{usersendto}\PDF·이미지 변환기.lnk"
Type: filesandordirs; Name: "{autoprograms}\PDF·이미지 변환기"
Type: files; Name: "{autodesktop}\PDF변환,편집기.lnk"
Type: files; Name: "{usersendto}\PDF변환,편집기.lnk"
Type: filesandordirs; Name: "{autoprograms}\PDF변환,편집기"
Type: files; Name: "{autodesktop}\BPDF 편집기.lnk"
Type: files; Name: "{usersendto}\BPDF 편집기.lnk"
Type: filesandordirs; Name: "{autoprograms}\BPDF 편집기"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{usersendto}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: sendto

[Run]
Filename: "{app}\{#AppExe}"; Description: "지금 실행"; Flags: nowait postinstall skipifsilent
; 자동 업데이트(조용한 설치) 뒤에는 프로그램을 다시 켠다
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
