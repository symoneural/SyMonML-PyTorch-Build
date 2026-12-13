# SyMoNeuRaL Mining OS — Failsafe A/B Slot U-Boot Boot Script (Antminer Zynq/BBB)
# Compiled with: mkimage -A arm -T script -C none -n "SymonA/B" -d boot.cmd boot.scr

if test -z "${symon_slot}"; then setenv symon_slot A; fi
if test -z "${bootcount}"; then setenv bootcount 0; fi

if test ${bootcount} -ge 3; then
    echo "SYMON-AB: 3 failed boots on Slot ${symon_slot} — rolling back automatically!"
    if test "${symon_slot}" = "A"; then
        setenv symon_slot B
    else
        setenv symon_slot A
    fi
    setenv bootcount 1
else
    setexpr bootcount ${bootcount} + 1
fi
saveenv

echo "SYMON-AB: Booting Slot ${symon_slot} (attempt ${bootcount}/3)"
if test "${symon_slot}" = "A"; then
    setenv bootargs "console=ttyPS0,115200 root=/dev/mmcblk0p2 ro rootwait symon.slot=A"
else
    setenv bootargs "console=ttyPS0,115200 root=/dev/mmcblk0p3 ro rootwait symon.slot=B"
fi
