# Adds "HumAlong" to the Desktop and the Start menu, with the app icon.
$root   = $PSScriptRoot
$target = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $target)) { Write-Host 'Run setup.bat first.'; exit 1 }
$shell  = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
foreach ($dir in $places) {
    $lnk = $shell.CreateShortcut((Join-Path $dir 'HumAlong.lnk'))
    $lnk.TargetPath       = $target
    $lnk.Arguments        = '"' + (Join-Path $root 'app.py') + '"'
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation     = (Join-Path $root 'icon.ico') + ',0'
    $lnk.Description      = 'HumAlong - sing along to any song'
    $lnk.Save()
}
Write-Host 'Added HumAlong to your Desktop and Start menu.'
