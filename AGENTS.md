# Head unit safety

**NEVER run `/sbin/shutdown` on the BMW NBT head unit.** This applies to humans and agents, whether working over
SSH, on the serial console, or through scripts or automation. The command causes a boot lock that can only be cleared
by disconnecting the vehicle battery.

To reset the head unit, **use the vehicle's ZGW (central gateway)** to send the diagnostic reset to the NBT.
Follow the [documented NBT reset procedure](src/idrive/reboot/README.md).

# Repository language

The repository language is **English**: code (identifiers, docstrings, comments), documentation, README files, and
commit messages. New files and edits are written in English.

**Exception — end-user-facing strings may be localized:** text shown to the driver in the car (the iDrive/HMI UI, e.g.
strings in `src/idrive/NbtAndroidAuto.xml`) and any other product UI aimed at end users is not covered by this rule and
may stay in or be translated to the appropriate target language.

Some older docs are still German (e.g. `docs/AA-AUDIO-PLAN.md`, `docs/CLUSTER-HUDTERMINAL.md`,
`docs/HW-VIDEO-PATH.md`); convert them to English only when asked or when substantially editing them.
