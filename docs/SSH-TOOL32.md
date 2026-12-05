# SSH am NBT prüfen/freischalten mit Tool32 (Schritt für Schritt)

Diese Anleitung ist die **risikoarme Phase 2** aus [SSH-ACTIVATION.md](SSH-ACTIVATION.md): mit **Tool32** (EDIABAS)
über das ENET-Kabel den SSH-Status des **originalen HU_NBT** auslesen und, falls der passende Job existiert,
freischalten.

> **Wichtige Erwartung:** Auf dem späten Softwarestand (I-Stufe ab ~2019, HU-Software von 2022) ist der SSH-Job
> möglicherweise **gar nicht vorhanden**. Genau das berichtet Issue #49 für einen baugleichen F11 (`NBT_O16255A`):
> im `_DEV_UDS.prg` wurde **kein** SSH-Job gefunden. Dann ist nicht Tool32 der Weg, sondern Methode C (HU Tool 2.6
> USB-BIN) oder A (FeatureInstaller). Das Auslesen in dieser Anleitung ist aber **zerstörungsfrei** – es lohnt sich
> als Erstes.

## 0. Voraussetzungen

- Windows-Laptop mit **EDIABAS + Tool32** (Teil von „BMW Standard Tools" / ISTA-P-Umgebung; Tool32 liegt z. B. unter
  `C:\EDIABAS\BIN\TOOL32.EXE`).
- **ENET-Kabel** (OBD → Ethernet), Zündung an (Klemme 15 / Motor aus reicht).
- E-Sys/ISTA **geschlossen** – immer nur ein Diagnoseprogramm gleichzeitig auf dem ENET-Bus.
- Vorher mit E-Sys das **Coding (FA + CAFD/NCD) gesichert** (siehe SSH-ACTIVATION.md, Phase 0).

## 1. EDIABAS auf ENET stellen

EDIABAS spricht per Default über OBD. Für ENET die `C:\EDIABAS\BIN\EDIABAS.INI` anpassen (vorher sichern):

```ini
[Configuration]
Interface = ENET

[ENET]
RemoteHost       = Auto             ; empfohlen; alternativ die GATEWAY-IP, NICHT die NBT-IP
DiagnosticPort   = 6801
ControlPort      = 6811
```

- Die Diagnose läuft über den **Gateway (ZGW) auf TCP 6801**, nicht über die NBT-IP direkt (der NBT lauscht dort
  nicht). `RemoteHost = Auto` lässt EDIABAS den Gateway per HSFZ-Broadcast selbst finden. Willst du eine feste IP,
  trage die **Gateway-Adresse** ein — sie steht in der Ausgabe von `nbt_ssh_probe.py` (Zeile „gateway: …“).
- Die Schlüssel- und Sektionsnamen (`[ENET]`, `DiagnosticPort`, `ControlPort`) hängen von der EDIABAS-Version ab —
  gegen deine vorhandene `EDIABAS.INI` abgleichen und vorher sichern.
- Prüfen, dass der Laptop im richtigen Netz ist: der Gateway muss auf `ping <Gateway-IP>` antworten (nur ein aktiver
  Ethernet-Adapter, WLAN aus, kein VPN, Firewall fürs 169.254er-Netz offen).

## 2. Tool32 starten und die NBT-SGBD laden

1. `TOOL32.EXE` starten.
2. **Datei → SGBD/Gruppendatei laden** (oder das Ordnersymbol). Die SGBD-Dateien (`*.prg`) liegen in
   `C:\EDIABAS\ECU\`.
3. Lade die HeadUnit-SGBD. Kandidaten, in dieser Reihenfolge probieren:
   - **`HU_NBT`** (die reguläre HU-SGBD),
   - **`_DEV_UDS`** (die generische UDS-SGBD – hier hat der #49-Autor gesucht),
   - ggf. eine Gruppendatei wie **`d_mostgw`** / `HU_NBT.grp`, falls einzeln nichts passt.
4. Nach dem Laden zeigt Tool32 links die **Jobliste** der SGBD.

## 3. Kommunikation testen (zerstörungsfrei)

Bevor irgendetwas Richtung SSH läuft, Kontakt bestätigen:

1. In der Jobliste einen reinen Lese-Job wählen, z. B. **`IDENT`**, **`INFO`** oder **`FS_LESEN`** (Fehlerspeicher
   lesen).
2. Job per Doppelklick ausführen (Parameter leer lassen).
3. Im Ergebnisfenster muss **`JOB_STATUS = OKAY`** stehen und sinnvolle Daten erscheinen. Fehler wie `IFH-0018`
   oder `IFH-0003` = Interface/Verbindung stimmt nicht → zurück zu Schritt 1.

## 4. SSH-Status lesen

1. In der Jobliste nach einem Job mit **`SSH`** oder **`TELNET`** im Namen suchen. Übliche Namen:
   - **`status_ssh`** (Status lesen – rein lesend),
   - `steuern_ssh_aktivieren` / `steuern_ssh_deaktivieren` (schalten),
   - alternativ `steuern_routine` (mit Argumenten).
2. **`status_ssh`** per Doppelklick ausführen (Parameter leer).
3. Ergebnis lesen: eine Statusvariable zeigt `aktiv`/`inaktiv` bzw. `1`/`0`.

**Kein SSH-Job in der Liste?** Dann ist dieser Weg auf deinem Stand versperrt (so wie in Issue #49). Nicht
weitersuchen/raten – weiter mit Methode C/A in SSH-ACTIVATION.md. Zum Dokumentieren die komplette Jobliste
exportieren: **Datei → drucken/als Text**, oder Job **`_JOBS`** ausführen (listet alle Jobs der SGBD).

## 5. SSH freischalten (nur wenn `status_ssh` existiert und „inaktiv" meldet)

1. Job **`steuern_ssh_aktivieren`** wählen.
2. Parameter: meist **leer** lassen; verlangt die SGBD einen Wert, **`1`** (einschalten) bzw. je nach PRG `0`.
   Wenn unklar, in der Job-Beschreibung (Tool32 zeigt Argumente/Results pro Job) nachsehen.
3. Ausführen. Auf **`JOB_STATUS = OKAY`** achten. Eine negative UDS-Antwort (`7F …`) heißt abgelehnt – häufig fehlt
   dann **SecurityAccess (UDS 27)**; dann greift dieser Weg nicht und du brauchst den Key (FeatureInstaller/flashxcode).
4. **`status_ssh`** erneut ausführen → muss jetzt „aktiv" zeigen.

## 6. NBT neu starten (Pflicht, damit der Dienst hochkommt)

- **Nicht** `shutdown`. Neustart über den ZGW-Reset: Tool32-Job **`STEUERGERAETE_RESET`** auf der NBT-SGBD, oder
  nach der Installation der Knopf **„NBT neu starten"** (siehe [src/idrive/reboot/README.md](../src/idrive/reboot/README.md)).

## 7. Prüfen, ob SSH offen ist

Am Laptop im ENET-Netz:

```
python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-tool32.json
```

(Die Baseline `baseline-before.json` stammt aus Phase 1 in [SSH-ACTIVATION.md](SSH-ACTIVATION.md).) Zeigt der Scan
**Port 22 oder 31 = open**, dann mit genau diesem Port einloggen — der Probe gibt den passenden `ssh`-Befehl bereits
aus, z. B. für Port 22:

```
ssh -p 22 -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@169.254.199.99
```

Einfacher ist der `~/.ssh/config`-Block aus [SSH-ACTIVATION.md](SSH-ACTIVATION.md) (dann `ssh nbt`). Kommt die
Passwortabfrage, ist SSH freigeschaltet. Das Root-Passwort steht bewusst nicht in diesem Repo (siehe
„Credentials" in [SSH-ACTIVATION.md](SSH-ACTIVATION.md)).

## SSH später wieder schließen

- Job **`steuern_ssh_deaktivieren`**, oder **`steuern_routine`** mit Argument **`TELNET_ZUGANG_AUS`**, danach
  NBT-Reset über den ZGW.

## Fehlerbilder kurz

| Symptom | Ursache / Abhilfe |
|---|---|
| `IFH-0018`, `IFH-0003`, `IFH-0010` | Interface/Verbindung: `EDIABAS.INI` auf ENET, IP, nur ein Adapter, kein VPN |
| Job läuft, aber `JOB_STATUS ≠ OKAY` | falsche SGBD geladen – andere PRG probieren (Schritt 2) |
| Antwort `7F 27` / `7F 31` / `7F 2E` | SecurityAccess nötig – ohne Key kein Tool32-Weg → Methode A |
| kein `*ssh*`-Job vorhanden | auf diesem Stand nicht unterstützt → Methode C (HU Tool 2.6) / A |

---

Nächster Schritt, falls Tool32 nicht greift: die **USB-BIN-Methode** (HU Tool 2.6, Stick eingesteckt lassen und neu
starten → Port 31) aus [SSH-ACTIVATION.md](SSH-ACTIVATION.md).
