# The certificate is imported only for the signing step on an ephemeral Windows runner.
$ErrorActionPreference = 'Stop'
$arch = $env:RUNNER_ARCH.ToLowerInvariant()
if ($env:ANGLE_URL -notmatch '^https://' -or $env:ANGLE_SHA256 -notmatch '^[a-f0-9]{64}$') {
    throw 'Set the verified ANGLE URL and SHA-256 for this architecture.'
}
$archive = Join-Path $env:RUNNER_TEMP angle.zip
$env:CROWNUI_ANGLE_DIR = Join-Path $env:RUNNER_TEMP angle
Invoke-WebRequest -Uri $env:ANGLE_URL -OutFile $archive
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $env:ANGLE_SHA256) {
    throw 'The ANGLE package digest does not match.'
}
Expand-Archive -Path $archive -DestinationPath $env:CROWNUI_ANGLE_DIR
$sdk = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
$tool = Get-ChildItem "$sdk\10.*\$arch\signtool.exe" | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $tool) { throw "Install the Windows $arch SDK." }
$env:PATH = "$($tool.DirectoryName);${env:ProgramFiles(x86)}\Inno Setup 6;$env:PATH"
if (-not (Get-Command ISCC.exe -ErrorAction SilentlyContinue)) {
    throw 'Install Inno Setup 6 before signing.'
}
$certificate = Join-Path $env:RUNNER_TEMP distribution.pfx
try {
    [IO.File]::WriteAllBytes($certificate, [Convert]::FromBase64String($env:WINDOWS_PFX))
    $password = ConvertTo-SecureString $env:WINDOWS_PFX_PASSWORD -AsPlainText -Force
    $env:WINDOWS_PFX = $null
    $env:WINDOWS_PFX_PASSWORD = $null
    $leaf = Import-PfxCertificate -FilePath $certificate -CertStoreLocation Cert:\CurrentUser\My -Password $password
    $env:CROWNOS_SIGNING_THUMBPRINT = $leaf.Thumbprint
    & ./migration-assistant/packaging/windows.ps1
} finally {
    if ($leaf) { Remove-Item "Cert:\CurrentUser\My\$($leaf.Thumbprint)" -DeleteKey }
    Remove-Item $certificate -ErrorAction SilentlyContinue
}
