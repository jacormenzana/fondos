# Registers the recurring Postgres backup tasks in Windows Task Scheduler (FND-0179 / FND-0073 / FND-0290 / FND-0407).
#
#   powershell -ExecutionPolicy Bypass -File scripts\mnt\sched\register_backup_tasks.ps1              # show what WOULD be registered
#   powershell -ExecutionPolicy Bypass -File scripts\mnt\sched\register_backup_tasks.ps1 -Register     # register the three tasks (re-registers with -Force)
#   powershell -ExecutionPolicy Bypass -File scripts\mnt\sched\register_backup_tasks.ps1 -Unregister   # remove them
#
# PRIORITY RULE (owner order 2026-11-14): a RUNNING WORK CYCLE ALWAYS WINS. Every task below ends in a script that reads the cycle lock first
# (scripts/mnt/lib/cycle_guard.sh) and, while a cycle runs, exits 75 = DEFERRED without touching the database. Each task therefore repeats HOURLY after its
# first trigger, so a backup deferred by a night-long cycle runs by itself in the first free hour: no manual step. A script that finds nothing to do exits at
# once (a set of today exists / the newest base is younger than 3 days), so the repetition costs nothing. The backup process itself runs at idle I/O class and the
# lowest CPU priority. (On 2026-11-14 the 01:00 base-backup task ran inside a cycle and a Postgres server process died: FND-0407.)
#
# Policy (FND-0179, owner-approved 2026-10-02; schedule changed by the owner on 2026-11-14 to WEEKLY, on Saturday afternoon, when the external disk D: is
# connected): a physical base backup when the newest is at least 3 days old (so, with the weekly run, once a week), keep the newest 2 bases, prune the WAL
# archive older than the oldest kept base right after a verified base, then mirror to D:. Logical dumps (owner order 2026-11-14): ONLY THE TWO NEWEST DATES
# kept, on the computer and on D:. FND-0488 (2026-12-15): this file now carries the schedule the owner registered (Saturday 14:48 / 14:54 / 15:20) plus the
# hourly retry it had lost, and a missing copy is reported: the daily missed-run check of the monthly tasks and the session pre-flight both say when the
# newest VERIFIED copy on D: is older than shared/backup_status.OFFBOX_MAX_AGE_DAYS (8 days).
#
#   Task 1  "Fondos PG basebackup+prune"   Saturday 14:48, repeats hourly for 8 h
#           setup_wal_archive.sh basebackup --if-due=3 && setup_wal_archive.sh prune --yes   (runs as root in WSL)
#           --if-due=3 takes a base only when the newest complete one is at least 3 days old; prune only runs if that succeeded (&&) and deletes nothing until
#           2 bases exist.
#   Task 2  "Fondos PG offbox copy"        Saturday 14:54, repeats hourly for 8 h (after the base backup)
#           backup_offbox.sh --no-dump --mirror-prune   (PITR rsync to D: and the guarded mirror of the source's pruning; it takes no dump of its own).
#   Task 3  "Fondos PG backup (rotating)"  Saturday 15:20, repeats hourly for 22 h
#           backup_rotating.sh   (cycle guard, pg_dump -Fc of fondos + gestion + roles into /mnt/backups/pg_fondos/dump, rotation to the 2 newest dates,
#           SHA-256-verified copy to D: and the same rotation there: it copies its own set, so it need not run before the off-box task). Independent of
#           the external disk: D: absent ends the run LOCAL_ONLY (exit 1). Replaces the old "Fondos PG logical dump" task (backup_live_pg.sh directly,
#           keep 7), removed on -Register.
#
# They run as the current user while logged on (same as the existing WSL keepalive task) and catch up after a missed start. Nothing here touches the
# database; the tasks do, when they fire. Re-registering (-Register) is the owner's step.
param([switch]$Register, [switch]$Unregister)

$ErrorActionPreference = 'Stop'
$repoWsl = '/mnt/c/desarrollo/fondos/scripts/mnt/backup'
$legacy = @('Fondos PG logical dump')
$tasks = @(
    @{ Name = 'Fondos PG basebackup+prune'; Day = 'Saturday'; At = '14:48'; RepeatMin = 60; ForHours = 8;
       Args = "-d Ubuntu -u root -- bash -c ""bash $repoWsl/setup_wal_archive.sh basebackup --if-due=3 && bash $repoWsl/setup_wal_archive.sh prune --yes""" },
    @{ Name = 'Fondos PG offbox copy'; Day = 'Saturday'; At = '14:54'; RepeatMin = 60; ForHours = 8;
       Args = "-d Ubuntu -u root -- bash $repoWsl/backup_offbox.sh --no-dump --mirror-prune" },
    @{ Name = 'Fondos PG backup (rotating)'; Day = 'Saturday'; At = '15:20'; RepeatMin = 60; ForHours = 22;
       Args = "-d Ubuntu -u root -- bash $repoWsl/backup_rotating.sh" }
)

if ($Register) {
    foreach ($name in $legacy) {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "removed (superseded): $name"
        }
    }
}

foreach ($t in $tasks) {
    $line = "{0,-30} every {1} at {2}, repeats every {3} min for {4} h: wsl.exe {5}" -f $t.Name, $t.Day, $t.At, $t.RepeatMin, $t.ForHours, $t.Args
    if ($Unregister) {
        foreach ($name in @($t.Name) + $legacy) {
            if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
                Unregister-ScheduledTask -TaskName $name -Confirm:$false
                Write-Host "removed: $name"
            }
        }
    }
    elseif ($Register) {
        $action   = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument $t.Args
        $trigger  = New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek $t.Day -At $t.At
        $repeat   = New-ScheduledTaskTrigger -Once -At $t.At -RepetitionInterval (New-TimeSpan -Minutes $t.RepeatMin) -RepetitionDuration (New-TimeSpan -Hours $t.ForHours)
        $trigger.Repetition = $repeat.Repetition
        $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
                        -ExecutionTimeLimit (New-TimeSpan -Hours 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $t.Name -Action $action -Trigger $trigger -Settings $settings `
            -Principal $principal -Description 'FND-0179/FND-0290/FND-0407 Postgres backups: cycle-aware, hourly retry' -Force | Out-Null
        Write-Host "registered: $line"
    }
    else { Write-Host "would register: $line" }
}
if (-not $Register -and -not $Unregister) { Write-Host "`nDry run only. Re-run with -Register to create the tasks, -Unregister to remove them." }
