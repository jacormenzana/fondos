#!/bin/bash
# scripts/mnt/lib/external_disk.sh -- the ONE place that names the external backup disk (owner, 2026-12-24: E:, before that D:).
#
# A new disk or letter: change EXT_DRIVE_DEFAULT here, nothing else. The scheduled tasks run these scripts from the repository, so they follow without being
# registered again. The disk needs a `desarrollo` folder in its root: the scripts refuse a disk without it (absent or wrong disk) and write only below
# <disk>/desarrollo/fondos/db/backups/pg_fondos.
# Older comments in the backup scripts that say "D:" mean this disk, whatever its letter.
#
# Usage (source it):  . "$(dirname "$0")/../lib/external_disk.sh"      gives EXT_DRIVE (letter), EXT_MNT (mount point in WSL), EXT_ROOT (backup root on the disk)
# Overrides: FONDOS_EXT_DRIVE (another letter for one run); OFFBOX_MNT (tests, other layouts: a set value also disables the mount attempt in the scripts).
EXT_DRIVE_DEFAULT=E
EXT_DRIVE=${FONDOS_EXT_DRIVE:-$EXT_DRIVE_DEFAULT}; EXT_DRIVE=${EXT_DRIVE%:}; EXT_DRIVE=${EXT_DRIVE^^}
EXT_MNT=${OFFBOX_MNT:-/mnt/${EXT_DRIVE,,}}
EXT_ROOT=$EXT_MNT/desarrollo/fondos/db/backups/pg_fondos
