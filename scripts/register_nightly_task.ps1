# Регистрация задачи Планировщика задач Windows для ночной синхронизации
# Vitro-tracker (локальный синк с Витрокад + публикация БД на сервер).
#
# Запуск (обычный PowerShell, без перезапуска от администратора):
#   powershell -ExecutionPolicy Bypass -File scripts\register_nightly_task.ps1
#
# Параметры:
#   -StartTime "03:00"  — время ежедневного запуска (МСК, время компьютера)
#   -TaskName "..."     — имя задачи в Планировщике
#   -LogonType S4U      — "Выполнять независимо от того, вошёл ли пользователь"
#                         (пароль Windows не требуется, работает и без входа в сеанс);
#                         "Interactive" — только когда пользователь вошёл в Windows.
#
# Что делает задача: <проект>\.venv\Scripts\python.exe scripts\nightly_sync_publish.py
# в рабочей папке <проект>.

param(
    [string]$TaskName = "VitroTracker Nightly Sync+Publish",
    [string]$StartTime = "03:00",
    [ValidateSet("S4U", "Interactive")]
    [string]$LogonType = "S4U"
)

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$Python     = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$Script     = Join-Path $ProjectDir "scripts\nightly_sync_publish.py"

if (-not (Test-Path -LiteralPath $Python)) { throw "Не найден Python: $Python" }
if (-not (Test-Path -LiteralPath $Script)) { throw "Не найден скрипт: $Script" }

$Action = New-ScheduledTaskAction `
    -Execute $Python `
    -Argument ('"{0}"' -f $Script) `
    -WorkingDirectory $ProjectDir

# Ежедневный запуск в 03:00.
$Trigger = New-ScheduledTaskTrigger -Daily -At $StartTime

# -StartWhenAvailable: если ПК был выключен в 03:00 — запустить при первой возможности.
# -WakeToRun: разбудить компьютер из сна. -ExecutionTimeLimit: не более 2 часов.
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -WakeToRun `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

$UserId = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$Principal = New-ScheduledTaskPrincipal `
    -UserId $UserId `
    -LogonType $LogonType `
    -RunLevel Highest

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description "Ежедневно: синхронизация БД Vitro-tracker с Витрокад и публикация на сервер" `
    -Force | Out-Null

Write-Host "Задача зарегистрирована: $TaskName"
Write-Host "  Время:   ежедневно в $StartTime"
Write-Host ('  Команда: {0} "{1}"' -f $Python, $Script)
Write-Host "  Папка:   $ProjectDir"
Write-Host "  Вход:    $LogonType"
Write-Host ""
Write-Host "Проверить:      Get-ScheduledTask -TaskName '$TaskName' | Format-List"
Write-Host "Запустить сейчас: Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Итог запуска:   Get-ScheduledTaskInfo -TaskName '$TaskName'"
Write-Host "Журнал:         $ProjectDir\data\nightly_sync.log"
