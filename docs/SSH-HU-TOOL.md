# SSH am NBT freischalten per HU Tool 2.6 (USB-BIN) — Methode C

Der **kostenlose Weg** aus [SSH-ACTIVATION.md](SSH-ACTIVATION.md), **verifiziert auf einem baugleichen Auto**:
Issue [#58](https://github.com/JayJay3071/nbt-android-auto/issues/58) dokumentiert genau diesen Erfolg auf einem
**F11 530d xDrive LCI 2014, original HU_NBT, `NBT_O16255A`** — also demselben Setup wie deins. Die Schritte unten sind
sein dokumentierter Ablauf.

> **Ergebnis bei ihm:** nach der USB-BIN-Prozedur war **TCP-Port 31 offen** (Port 22 blieb zu), Root-Login per SSH
> möglich (`uid=0(root)`). Der Installer dieses Projekts kann den SSH-Port frei wählen — für Port 31 wichtig.

## Wichtige Warnungen zuerst

- **HU Tool ist Community-Software, kein BMW-Werkzeug.** In Issue #58 wird berichtet, dass **gecrackte/zweifelhafte
  Versionen Head-Units gebrickt** haben und dass ein Mirror **Malware** enthielt. Lade das Tool nur aus einer Quelle,
  der du vertraust, prüfe es vorher (VirusTotal), und arbeite auf eigenes Risiko.
- **Reihenfolge der Sicherungen** (der Daten-Backup braucht bereits laufendes SSH, geht also erst **nach** dieser
  Methode):
  - **Vorher (Phase 0, ohne SSH):** mit E-Sys SVT, FA und HU-Coding (CAFD/NCD) sichern — die einzige Sicherung, die
    jetzt möglich ist, und die Basis für die Recovery.
  - **Direkt nach dem Login, vor jeder Installation (Phase 4):** die eigenen HMI-Daten mit
    `scripts/nbt_data_backup.py` sichern.
  - Die **Recovery-Prozedur** steht jetzt in [SSH-ACTIVATION.md](SSH-ACTIVATION.md) (Abschnitt „Recovery").
- **Nie `shutdown`** auf dem NBT — Boot-Lock, nur per Batterie-Abklemmen lösbar. Neustart ausschließlich über den
  ZGW-Reset oder den Ruhezyklus.

## Voraussetzungen

- Windows-Laptop, **HU Tool 2.6**.
- **USB-Stick**, als **FAT32 mit MBR** formatiert (nicht GPT).
- ENET-Kabel für die spätere Kontrolle; der Patch selbst läuft nur über den USB-Port im Fahrzeug.

## Schritt für Schritt (nach Issue #58)

1. In **HU Tool 2.6** unter **Patching → NBT-SSH** die Datei **`UPD01234.bin`** erzeugen.
2. USB-Stick als **FAT32 / MBR** formatieren.
3. `UPD01234.bin` ins **Wurzelverzeichnis** des Sticks kopieren.
4. Stick in den **original USB-Port in der Armlehne** stecken.
5. Am iDrive: **Einstellungen → Software-Update → Software aktualisieren** wählen.
6. Es erscheint **„Operation currently not available"** — das ist hier **erwartet** und bedeutet nicht Scheitern.
7. **Stick stecken lassen** und das Auto in den Ruhezustand gehen lassen (bei ihm über Nacht).
8. Am nächsten Zugriff: Laptop per ENET verbinden und die Ports prüfen (siehe unten). Bei ihm war **Port 22 weiter zu,
   Port 31 offen**.

> Hintergrund: In Issue [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) wird zusätzlich der Tipp
> genannt, das NBT **mit eingestecktem Stick neu zu starten**, statt auf den Ruhezyklus zu warten. Ob Ruhezyklus oder
> Reboot den Ausschlag gibt, ist nicht abschließend geklärt — beides zielt auf dasselbe.
>
> **Neustart nur so:** ZGW-Reset (Tool32-Job `STEUERGERAETE_RESET` auf der HU-SGBD = UDS `11 01`, siehe
> [src/idrive/reboot/README.md](../src/idrive/reboot/README.md)) oder den Ruhezyklus. **Nie `shutdown`/`reboot` aus
> der Root-Shell** — Boot-Lock.

## Kontrolle

Am Laptop im ENET-Netz:

```
python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json
```

(Die Baseline `baseline-before.json` stammt aus Phase 1 in [SSH-ACTIVATION.md](SSH-ACTIVATION.md); der Vergleich zeigt
genau, welcher Port von `closed` auf `open` gewechselt ist.) Zeigt der Scan **Port 31 = open** (oder 22), dann
einloggen — der NBT nutzt ein altes OpenSSH (5.2), daher die Legacy-Optionen und der **nicht-Standard-Port**:

```
ssh -p 31 -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@169.254.199.99
```

Nach dem Login kurz prüfen:

```
id        # erwartet: uid=0(root) gid=0(root)
```

Damit ist SSH-Root bestätigt. Das Root-Passwort steht bewusst nicht in diesem Repo (siehe „Credentials" in
[SSH-ACTIVATION.md](SSH-ACTIVATION.md)); Quelle ist der Community-Thread (supramkv).

> **Offener Punkt — Port 31 wieder schließen:** Wie man die BIN-Methode rückgängig macht und Port 31 wieder
> schließt, ist in #58 **nicht** dokumentiert. Method B's `steuern_ssh_deaktivieren` greift nur, falls dieser Job
> existiert (auf dieser Firmware unwahrscheinlich). Vor dem Test klären, falls dauerhaft offenes SSH nicht
> akzeptabel ist.

## Wenn es nicht klappt

- Stick-Format prüfen (muss FAT32 **mit MBR** sein, Datei im Wurzelverzeichnis, Name `UPD…bin`).
- Länger warten / einen echten Reboot mit eingestecktem Stick probieren (#49).
- Festplatten-NBT: Berichte sagen, bei defekter/anders strukturierter NBT-HDD funktioniert die BIN-Methode nicht.
- Scheitert es ganz: **FeatureInstaller / flashxcode** (Methode A in SSH-ACTIVATION.md).

## Danach (nur zur Einordnung, außerhalb des SSH-Tests)

Für den Menüeintrag *Multimedia → Android Auto / CarPlay* braucht es laut #58 zusätzlich das **FA-Code 6NR** (neben
6NH), in E-Sys codiert. Das betrifft die spätere CarPlay-Installation, nicht die SSH-Aktivierung.
