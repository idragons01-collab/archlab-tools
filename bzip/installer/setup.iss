; B급zip 설치 프로그램 (Inno Setup 6)
#define AppName "B급zip"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppExe "B급zip.exe"

[Setup]
CloseApplications=force
RestartApplications=no
AppId={{C2D7E0B4-5A1F-4E36-9B8C-71F0A6D3E945}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=archlab-tools
DefaultDirName={autopf}\B급zip
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UsedUserAreasWarning=no
OutputDir=..\..\dist-installer
OutputBaseFilename=B-zip-Setup-{#AppVersion}
SetupIconFile=..\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; GroupDescription: "추가 작업:"
Name: "menu"; Description: "탐색기 오른쪽 클릭 메뉴에 넣기 (알아서 풀기, 압축하기)"; GroupDescription: "추가 작업:"

[Files]
Source: "..\..\dist\B급zip\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; 메뉴를 빼고 다시 설치하면 예전 메뉴가 남지 않게
Type: files; Name: "{usersendto}\B급zip으로 압축하기.lnk"

[Registry]
; 압축 파일 종류 이름과 여는 방법. 지금 쓰는 기본 프로그램은 건드리지 않고 고를 수 있는 목록에만 넣는다
Root: HKA; Subkey: "Software\Classes\Bgzip.Archive"; ValueType: string; ValueName: ""; ValueData: "압축 파일"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Bgzip.Archive\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"
Root: HKA; Subkey: "Software\Classes\Bgzip.Archive\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""
Root: HKA; Subkey: "Software\B급zip\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\B급zip\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "압축 풀기와 압축하기"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#AppName}"; ValueData: "Software\B급zip\Capabilities"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.zip\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".zip"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.7z\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".7z"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.rar\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".rar"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.alz\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".alz"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.egg\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".egg"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.tar\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tar"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.gz\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".gz"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.tgz\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tgz"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.bz2\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".bz2"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.xz\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".xz"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.txz\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".txz"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.zst\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".zst"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.lzh\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".lzh"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.cab\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cab"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.iso\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".iso"; ValueData: "Bgzip.Archive"
Root: HKA; Subkey: "Software\Classes\.001\OpenWithProgids"; ValueType: string; ValueName: "Bgzip.Archive"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\B급zip\Capabilities\FileAssociations"; ValueType: string; ValueName: ".001"; ValueData: "Bgzip.Archive"
; 오른쪽 클릭 메뉴
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zip\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zip\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zip\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zip\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.7z\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.7z\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.7z\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.7z\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.rar\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.rar\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.rar\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.rar\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.alz\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.alz\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.alz\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.alz\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.egg\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.egg\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.egg\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.egg\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tar\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tar\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tar\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tar\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gz\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gz\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gz\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gz\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tgz\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tgz\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tgz\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tgz\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bz2\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bz2\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bz2\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bz2\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.xz\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.xz\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.xz\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.xz\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.txz\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.txz\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.txz\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.txz\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zst\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zst\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zst\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zst\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lzh\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lzh\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lzh\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lzh\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.001\shell\BgzipSmart"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 알아서 풀기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.001\shell\BgzipSmart"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.001\shell\BgzipSmart"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.001\shell\BgzipSmart\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --smart ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\*\shell\BgzipPack"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 압축하기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\*\shell\BgzipPack"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\*\shell\BgzipPack"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\*\shell\BgzipPack\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --compress ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\Directory\shell\BgzipPack"; ValueType: string; ValueName: ""; ValueData: "B급zip으로 압축하기"; Tasks: menu; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\BgzipPack"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe},0"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\Directory\shell\BgzipPack"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\Directory\shell\BgzipPack\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" --compress ""%1"""; Tasks: menu
; 메뉴를 빼고 다시 설치하면 지운다
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zip\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.7z\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.rar\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.alz\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.egg\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tar\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gz\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tgz\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bz2\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.xz\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.txz\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.zst\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.lzh\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.001\shell\BgzipSmart"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\*\shell\BgzipPack"; ValueType: none; Tasks: not menu; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\Directory\shell\BgzipPack"; ValueType: none; Tasks: not menu; Flags: deletekey

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} 제거"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{usersendto}\B급zip으로 압축하기"; Filename: "{app}\{#AppExe}"; Parameters: "--compress"; Tasks: menu

[Run]
Filename: "{app}\{#AppExe}"; Description: "지금 실행"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
