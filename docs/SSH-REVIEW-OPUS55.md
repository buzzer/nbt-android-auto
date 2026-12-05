# Review: SSH-Aktivierung als Test & Datensicherung (Opus 5.5)

Ergebnis des Auftrags aus [SSH-TEST-PLAN-OPUS55.md](SSH-TEST-PLAN-OPUS55.md). Ursprünglich reiner Review; am 2026-12-05
wurden auf Wunsch des Auftraggebers **P1 und P2 direkt umgesetzt** (Skripte und Doku), nichts am Fahrzeug ausgeführt.

> **Umsetzungsstand (2026-12-05):** P1 (#1–#8) und P2 (#9–#17) sind **umgesetzt**. Beim Neuschrieb der Skripte wurden
> die meisten P3-Punkte gleich miterledigt: #18 (Discovery-Deadline + Broadcast-Fallback), #19 (Exit-Codes),
> #20 (JSON `schema`/`timestamp`, Ports als Objekte), #22 (Streaming + Idle-Timeout), #23 (`--list-only` legt kein
> Verzeichnis an), #24 (ein Passwort-Pfad, Warnung vor `--password`), #25 (voller OpenSSH-Fingerprint im Manifest),
> #26 (Windows-sichere Dateinamen), #27 (Allowlist im Exec-Wrapper). **Offen:** #21 (Nicht-UTF-8-Dateinamen als Bytes
> führen — unwahrscheinlich bei HMI-Daten) und #28 (einheitliche Sprache je Doku-Set — **Entscheidung nötig**).
> Geänderte Dateien: `scripts/nbt_data_backup.py`, `scripts/nbt_ssh_probe.py`, `docs/SSH-ACTIVATION.md`,
> `docs/SSH-TOOL32.md`, `docs/SSH-HU-TOOL.md`. Die Findings-Tabellen unten sind der Befund **vor** der Umsetzung und
> bleiben als Begründung stehen. Recherche nach weiteren freien SSH-Methoden: §6.

Geprüft: `docs/SSH-ACTIVATION.md`, `docs/SSH-TOOL32.md`, `docs/SSH-HU-TOOL.md`, `scripts/nbt_ssh_probe.py`,
`scripts/nbt_data_backup.py`, gegen `src/idrive/reboot/nbt_reset.c`, `src/idrive/reboot/README.md` und
`installer/nbt_aa_installer.py` (`find_gateway`, `Nbt`).

Priorität: **P1** = falsches Ergebnis / Abbruch / irreführende Anleitung, **P2** = Lücke im Testzweck,
**P3** = Robustheit/Komfort.

---

## 1. Findings — priorisiert

### P1

| # | Fundstelle | Problem | Vorschlag |
|---|---|---|---|
| 1 | `nbt_data_backup.py:173,177` | `cat` läuft mit `check=True`. **Eine** nicht lesbare Datei (Rechte, Symlink auf Verzeichnis, Datei während des Laufs gelöscht) beendet den ganzen Backup per `SystemExit`. Weil `manifest.json` erst am Ende geschrieben wird (`:204`), ist danach **kein Manifest** da, obwohl schon Dateien auf der Platte liegen. | `check=False`, Fehler pro Datei als `"error": "<stderr>"` ins Manifest, weitermachen. Manifest inkrementell schreiben (siehe Schnittstelle, §3). |
| 2 | `nbt_data_backup.py:127-138` | `ls -1ap` unterscheidet nur „Verzeichnis / alles andere“. **Symlinks auf Verzeichnisse** bekommen kein `/` → `cat` scheitert → Abbruch (#1). **FIFOs/Gerätedateien/Sockets** gelten als Datei: `wc -c <` und `cat` auf eine FIFO **blockieren** bis zum 120-s-Timeout → `SystemExit("Timeout")` → Abbruch. | Pro Verzeichnis **einen** Typ-Lauf machen statt `ls -p` (siehe §3, `list_entries`): `[ -L ]`, `[ -d ]`, `[ -f ]`, sonst „other“. Nur reguläre Dateien lesen; Symlinks mit Ziel (`ls -l`) ins Manifest, **nicht folgen**. |
| 3 | `nbt_data_backup.py:162,173-192` | Die Doku verspricht „checks sizes“ (SSH-ACTIVATION.md:103, Plan Aufgabe 3), der Code **vergleicht `wc -c` nicht** mit `len(data)`. Ein abgeschnittener Read fällt nur auf, wenn beide Reads gleich abgeschnitten sind – gar nicht. | `size_remote` und `size_local` ins Manifest, bei Abweichung `"status": "size_mismatch"`. |
| 4 | `nbt_data_backup.py:178-192,254` | Bei `DIFF` (Re-Read ungleich) wird die Datei trotzdem als `ok` gezählt; am Ende steht immer **`BACKUP OK`** mit Exit-Code 0, auch bei DIFF/Skip/Fehler. | Status pro Datei (`ok`, `diff`, `size_mismatch`, `skipped`, `error`, `not_regular`); Zusammenfassung pro Status; Exit-Code `0` nur wenn alle regulären Dateien `ok`, sonst `1`. Bei DIFF bis zu N-mal neu lesen (HMI schreibt evtl. gerade). |
| 5 | `SSH-TOOL32.md:28-33` | `RemoteHost = 169.254.199.99 ; IP des NBT` — die Diagnose läuft laut SSH-ACTIVATION.md:22 **über den Gateway (ZGW) auf TCP 6801**, nicht über die NBT-IP. Mit der NBT-IP bekommt Tool32 keine Verbindung (der NBT lauscht nicht auf 6801). Auch die Sektion/Schlüsselnamen (`[ENET]`, `DiagnosticPort`, `ControlPort`) sind nicht gegen die installierte EDIABAS-Version belegt. | `RemoteHost = Auto` als Default, alternativ **die Gateway-IP** aus `nbt_ssh_probe.py` (Zeile „gateway: …“). Hinweis: „Schlüsselnamen gegen die eigene `EDIABAS.INI` prüfen (Version abhängig)“. Der `ping` in Schritt 1 sollte den Gateway anpingen. |
| 6 | `SSH-TOOL32.md:99`, `nbt_ssh_probe.py:231` | SSH-Aufruf **ohne `-p`**. Nach Methode C ist SSH auf **Port 31** (SSH-ACTIVATION.md:30-32, 54); der Probe-Hinweis `try: ssh root@…` führt also auf den geschlossenen Port 22 und ohne Legacy-Optionen. | Probe: konkreten Befehl mit dem tatsächlich offenen Port und den Legacy-Optionen ausgeben. Tool32-Doku: `ssh -p <offener Port> …` + Verweis auf den Ergebnis-Port des Probes. Einheitlich ein `~/.ssh/config`-Block (§2.4). |
| 7 | `SSH-TOOL32.md:102`, `SSH-HU-TOOL.md:63` | „Root-Passwort: siehe SSH-ACTIVATION.md / supramkv-Thread“ — SSH-ACTIVATION.md enthält **weder** Passwort noch supramkv-Verweis. Toter Verweis. | Verweis auf SSH-ACTIVATION.md entfernen; neutral formulieren: „Das Root-Passwort steht bewusst nicht in diesem Repo; Quelle: Community-Thread (supramkv).“ Kein Passwort ins Repo aufnehmen. |
| 8 | `SSH-HU-TOOL.md:16-17` | „**Vorher** Coding + **Daten** sichern (… Backup-Abschnitt dort)“ — der HMI-Daten-Backup braucht **bereits laufendes SSH**, ist vor Methode C also unmöglich. Die Reihenfolge Backup-vor-Eingriff ist so nicht umsetzbar. | Trennen: **vor** dem Eingriff = E-Sys-Coding-Backup (FA, SVT, CAFD/NCD) + Probe-Baseline; **direkt nach** dem SSH-Login und **vor** jeder Installation = HMI-Daten-Backup mit `nbt_data_backup.py`. |

### P2

| # | Fundstelle | Problem | Vorschlag |
|---|---|---|---|
| 9 | `SSH-ACTIVATION.md:73-82` | „Recommended order“ endet mit dem Öffnen von SSH. Das **zweite Ziel (Daten sichern & sichten)** fehlt in der Reihenfolge; der Backup-Abschnitt steht abgesetzt zwischen den Issue-Zusammenfassungen (`:95`). | Reihenfolge auf Phasen 0–5 umbauen (Text in §2.1). Die Issue-Zusammenfassungen ans Ende („Quellen“). |
| 10 | alle drei Docs | **Keine Vorher-/Nachher-Baseline.** Der Probe wird erwähnt, aber nicht gespeichert und nicht verglichen; der JSON-Output hat keinen Zeitstempel. | Probe: `timestamp`, `--out FILE`, `--compare FILE`. Doku: `baseline-before.json` in Phase 1, `after-…json` nach jedem Versuch (§2.1, §4). |
| 11 | alle drei Docs | **Keine Recovery-Prozedur** (SSH-HU-TOOL.md:17 sagt das sogar selbst). | Abschnitt „Recovery“ in SSH-ACTIVATION.md (Text in §2.2). |
| 12 | `SSH-HU-TOOL.md:33-40` | „Neu starten mit eingestecktem Stick“ ohne Angabe **wie**. Ein Nutzer mit Root-Shell könnte zu `shutdown`/`reboot` greifen. | Ausdrücklich: Neustart **nur** über ZGW-Reset (Tool32 `STEUERGERAETE_RESET` auf der HU-SGBD) oder Ruhezyklus; nie `shutdown`. |
| 13 | `SSH-HU-TOOL.md` | Es fehlt, wie man Methode C **wieder rückgängig** macht (Port 31 schließen). Für einen „Test“ gehört das zum Plan. | Als **offenen Punkt** vermerken („in #58 nicht dokumentiert; vor dem Test klären“), nicht raten. |
| 14 | `nbt_ssh_probe.py:131-146` | Jeder `OSError` außer `ECONNREFUSED` wird „filtered“. `EHOSTUNREACH`/`ENETUNREACH` (NBT nicht erreichbar / falsches Netz) sieht damit genauso aus wie „Port gefiltert“ — die Baseline „22/31 zu“ ist dann wertlos. | Zustände `open`, `closed`, `timeout`, `unreachable` (+ `errno`). Gesamturteil `nbt_reachable` = mindestens ein Port `closed` oder `open`. |
| 15 | `nbt_ssh_probe.py` | Kein zerstörungsfreier **SSH-Banner-Check**. Damit ließe sich bei offenem Port belegen, dass es wirklich sshd ist (`SSH-2.0-OpenSSH_5.2 QNX_Secure_Shell`, #58), ohne Login. | `--banner` (Default an für offene Ports): TCP-Connect, bis 255 Byte/2 s lesen, schließen. Kein Senden. `ssh_open` aus dem Banner ableiten statt aus der fest kodierten Liste `(22, 31)` (`:189`). |
| 16 | `SSH-ACTIVATION.md` / Probe | Hinweis fehlt, dass auf dem Gateway-Port 6801 **nur ein Diagnose-Client** gleichzeitig sein sollte (in SSH-TOOL32.md:18 steht es für Tool32/E-Sys). Der Probe öffnet 6801 ebenfalls. | Im Probe-Docstring und in Phase 1: „Tool32/E-Sys/ISTA vorher schließen“. |
| 17 | `SSH-TOOL32.md:19`, `SSH-HU-TOOL.md:16` | Verweis auf „**Schritt 0**“ in SSH-ACTIVATION.md — den gibt es nicht (Abschnitt heißt „Verify the unit first (E-Sys)“). | Nach dem Umbau (§2.1) auf „Phase 0“ verweisen bzw. Anker `#phase-0`. |

### P3

| # | Fundstelle | Problem | Vorschlag |
|---|---|---|---|
| 18 | `nbt_ssh_probe.py:57-75` | Discovery ohne Gesamt-Deadline (jedes nicht passende Paket startet den 4-s-Timeout neu) und ohne Fallback auf `255.255.255.255`, den `nbt_reset.c:68` hat. | Deadline wie `find_gateway` im Installer; zweiter Versuch auf `255.255.255.255`. |
| 19 | `nbt_ssh_probe.py:235` | Exit-Code immer 0 → nicht skriptbar. | `0` = SSH offen, `1` = zu, `2` = NBT unerreichbar, `3` = Diagnosekanal gestört. |
| 20 | `nbt_ssh_probe.py:204` | JSON-Keys der Scans werden zu Strings (`"22"`), keine Tool-Version/Zeit. | `"schema": 1`, `timestamp`, `ports` als Liste von Objekten `{port, state, errno, banner}`. |
| 21 | `nbt_data_backup.py:131` | Dateinamen werden mit `errors="replace"` dekodiert. Ein Nicht-UTF-8-Name wird zu `�`, `cat` findet die Datei nicht → Abbruch (#1). | Namen als Bytes behandeln (`surrogateescape`), für den Remote-Befehl die Original-Bytes quoten. |
| 22 | `nbt_data_backup.py:78-101,246` | Ganze Dateien im RAM; 120-s-Timeout fest. Bei 128 MB-Limit und OpenSSH 5.2 auf QNX (realistisch wenige MB/s) läuft eine große Datei in den Timeout → Abbruch. Für die erwarteten ~1 MB (#58) unkritisch. | Streaming: Chunks direkt in `*.part` schreiben, SHA-256 inkrementell; Timeout als **Leerlauf**-Timeout (keine Daten seit 30 s), nicht als Gesamtdauer. Zweiter Read nur hashen, nicht puffern. |
| 23 | `nbt_data_backup.py:194` | `--list-only` legt trotzdem das (leere) Ausgabeverzeichnis an. | `makedirs` nur ohne `--list-only`. |
| 24 | `nbt_data_backup.py:227-232` | Beide Zweige fragen das Passwort identisch ab (toter Sonderfall). `--password` landet in Shell-History/`ps`. | Auf eine Abfrage reduzieren; in der Hilfe `NBT_SSH_PASSWORD` bzw. Prompt empfehlen. |
| 25 | `nbt_data_backup.py:56,71-72` | `AutoAddPolicy`, Fingerprint auf 32 Hex-Zeichen gekürzt und nicht im Manifest. | Voller Fingerprint im OpenSSH-Format (`SHA256:base64`) ins Manifest; optional `--expect-hostkey`. |
| 26 | `nbt_data_backup.py:182` | Remote-Namen mit `:`/`?`/`*`/`\` sind unter Windows ungültig (die Projekt-Tooling ist teils Windows). | Beim Schreiben ersetzen, Originalname im Manifest. |
| 27 | `nbt_data_backup.py` | Defense in depth fehlt: `run()` nimmt jeden Befehl an. | Allowlist im Wrapper: nur `ls`, `cat`, `wc`, `id`, `uname`, `test` sowie der feste Listing-Einzeiler; alles andere → Exception. Damit ist auch `shutdown` strukturell ausgeschlossen. |
| 28 | Sprache | SSH-ACTIVATION.md ist Englisch, SSH-TOOL32/HU-TOOL Deutsch. Gemischt verlinkt. | Eine Sprache je Doku-Set festlegen (Entscheidung des Auftraggebers). |

### Geprüft und in Ordnung

- **HSFZ-Frame im Probe** (`nbt_ssh_probe.py:98-100`) = `nbt_reset.c:86` bis auf den UDS-Teil: `00 00 00 04 00 01 F4 63 3E 00`.
  Ack-Behandlung (`ctrl 0x0002`), Body-Offset `[2:]` und `7F xx 78`-Pending entsprechen `nbt_reset.c:123-126`.
  Positive Antwort `7E` auf `3E 00` ist korrekt (kein suppressPosRsp-Bit).
- **Discovery-Payload** `00 00 00 00 00 11` = `nbt_reset.c:44` = `find_gateway` im Installer.
- **Probe ist zerstörungsfrei**: keine 0x27/0x2E/0x31/0x11, nur TesterPresent und TCP-Connects.
- **Backup-Skript ändert nichts**: nur `ls`, `wc`, `cat`, `id`, `uname`; Quoting via `shquote` korrekt;
  `auth_timeout=60`, Port 31 und Legacy-Hinweis (paramiko 3.x) konsistent mit dem Installer.
- **Port 31 vs. 22**: SSH-ACTIVATION.md und SSH-HU-TOOL.md sind konsistent (31 nach Methode C). Abweichend nur
  SSH-TOOL32.md und der Probe-Hinweis (#6).
- **`shutdown`-Verbot** steht in SSH-ACTIVATION.md:128, SSH-TOOL32.md:85, SSH-HU-TOOL.md:18. Fehlt nur beim
  Neustart-Tipp in Methode C (#12) und als Hinweis im Backup-Skript-Docstring.

---

## 2. Text-/Strukturvorschläge für die Doku

### 2.1 Neue Reihenfolge in `SSH-ACTIVATION.md` (ersetzt „Recommended order“)

```markdown
## Test procedure for this car

### Phase 0 — Backup before any change (no SSH needed)
- E-Sys: read and save SVT, FA, and HU_NBT coding (CAFD/NCD). Confirm the ECU is HU_NBT.
- Note the I-Stufe and HU software version.

### Phase 1 — Baseline (read-only)
Close Tool32/E-Sys/ISTA (one diagnostic client on the gateway at a time), then:
    python3 scripts/nbt_ssh_probe.py --json --out baseline-before.json
Expected: diag ok, NBT reachable, 22/31 closed. "unreachable" means network setup, not SSH state.

### Phase 2 — Method B check (read-only): Tool32 `status_ssh` / job list → SSH-TOOL32.md
### Phase 3 — Method C: HU Tool 2.6 USB-BIN → SSH-HU-TOOL.md
After each attempt:
    python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json --out after-method-c.json

### Phase 4 — Data backup (first thing after login, before installing anything)
    python3 scripts/nbt_data_backup.py --list-only --out nbt-survey.json
    python3 scripts/nbt_data_backup.py --out nbt-backup-YYYYMMDD
Success = exit code 0, all files "ok", manifest.json present. Keep the folder read-only and copy it off the laptop.

### Phase 5 — Inspect
Read the backup offline (manifest.json, files). Nothing is written back to the car.

Fallbacks: method A (FeatureInstaller/flashxcode), method E (UART). See "Recovery" if the unit misbehaves.
```

### 2.2 Neuer Abschnitt „Recovery“ in `SSH-ACTIVATION.md`

```markdown
## Recovery

Never `/sbin/shutdown` (boot lock, battery disconnect only).

1. Unit hangs / black screen after method C: remove the USB stick, then reset the NBT through the gateway
   (Tool32 `STEUERGERAETE_RESET` on the HU SGBD = UDS 11 01, as in src/idrive/reboot/README.md). Wait several minutes.
2. Still not up: let the car go fully to sleep (lock, wait for bus sleep), then retry.
3. Coding lost or functions missing: recode HU_NBT from the Phase 0 CAFD/NCD backup in E-Sys.
4. Last resort: battery disconnect (also the only cure for a shutdown boot lock); then dealer/ISTA flash.
5. Open point: how to close port 31 again after method C is not documented in #58 — clarify before the test.
```

### 2.3 Korrekturen in `SSH-TOOL32.md`

- Schritt 1: `RemoteHost = Auto ; oder die Gateway-IP aus nbt_ssh_probe.py (nicht die NBT-IP)`,
  Hinweis „Schlüsselnamen gegen die eigene EDIABAS.INI prüfen“, `ping <Gateway-IP>`.
- Schritt 7: `python3 scripts/nbt_ssh_probe.py --json --compare baseline-before.json` (statt `--scan-gateway`) und
  `ssh -p <Port aus dem Probe> …`.
- Passwort-Hinweis wie in #7.

### 2.4 Einheitlicher SSH-Aufruf (in SSH-ACTIVATION.md, von den anderen Docs referenziert)

```
Host nbt
    HostName 169.254.199.99
    Port 31
    User root
    HostKeyAlgorithms +ssh-rsa
    MACs +hmac-sha1
```

Danach überall nur noch `ssh nbt`. Abweichende Ports (z. B. 22 nach Methode B) mit `ssh -p 22 nbt`.

---

## 3. Entwurf: Schnittstelle des Backup-Helfers

```
nbt_data_backup.py [--host H] [--port 31] [--user root]
                   [--remote-dir /var/opt/hmi/data/rw/] [--out DIR]
                   [--list-only]                 # survey; writes DIR/listing.json only if --out given
                   [--verify N]                  # reads per file, default 2; 1 = no re-read
                   [--retries N]                 # extra reads on DIFF, default 2
                   [--max-file-mb 128]
                   [--idle-timeout 30]           # seconds without data, not total duration
                   [--resume]                    # skip files already "ok" in DIR/manifest.jsonl
                   [--expect-hostkey SHA256:...]
                   [--no-inspect]
Exit: 0 all regular files ok | 1 some not ok | 2 connection/auth failure
```

Bausteine:

```python
def list_entries(nbt, directory) -> list[Entry]:
    """One exec per directory; type from test, not ls -p. Entry(name_bytes, kind in {f,d,l,o}, link_target)."""
    # remote: cd DIR && for f in .* *; do
    #   case "$f" in .|..) continue;; esac; [ -e "$f" ] || [ -L "$f" ] || continue
    #   if [ -L "$f" ]; then t=l; elif [ -d "$f" ]; then t=d; elif [ -f "$f" ]; then t=f; else t=o; fi
    #   echo "$t $f"; done
    # (Newline-free names assumed; verify on the unit with --list-only first. If the shell lacks [ -L ],
    #  fall back to parsing the mode column of `ls -la`.)

def fetch(nbt, path, dest_part, idle_timeout) -> (size, sha256):
    """Stream `cat -- path` into dest_part chunk by chunk, hashing on the way. No full-file buffer."""

def backup_file(nbt, entry, ...) -> dict:
    """wc -c, then fetch, then (verify-1)x hash-only re-read; retry on DIFF; rename .part -> final on ok.
    Returns {path, kind, size_remote, size_local, sha256, reads, status, error?, link_target?}."""
```

Manifest: `manifest.jsonl` (eine Zeile pro Datei, sofort geschrieben → Abbruch-sicher, Basis für `--resume`) plus am
Ende `manifest.json` mit Kopf (`created`, `host`, `port`, `hostkey_sha256`, `remote_dir`, `id`, `uname`, Zähler pro
Status, `tool_version`).

Allowlist in `run()`: erlaubte erste Tokens `ls cat wc id uname test cd` plus der feste Listing-Einzeiler.

---

## 4. Entwurf: Probe-Erweiterungen

```
nbt_ssh_probe.py ... [--banner/--no-banner] [--out FILE] [--compare FILE]
JSON:
{ "schema": 1, "timestamp": "...", "nbt": "...", "gateway": "...", "gateway_source": "...",
  "diag": {"result": "ok", "message": "..."},
  "nbt_reachable": true,
  "nbt_ports": [{"port": 31, "state": "open", "errno": null, "banner": "SSH-2.0-OpenSSH_5.2 QNX_Secure_Shell"}],
  "ssh_ports": [31] }
--compare: prints only changed fields, e.g. "port 31: closed -> open (SSH-2.0-OpenSSH_5.2 ...)".
Exit: 0 SSH open | 1 closed | 2 NBT unreachable | 3 diag channel failed
```

---

## 5. Empfohlene Umsetzungsreihenfolge

1. Backup-Skript: #1–#4 (Robustheit, Status, Exit-Code, Größenvergleich) und #2 (Dateitypen). Vorher sollte
   `--list-only` am Auto zeigen, ob `[ -L ]` in der QNX-Shell geht.
2. Doku: #5–#8 (falsche Anleitungsteile), danach Phasenstruktur + Recovery (§2.1/2.2).
3. Probe: #14, #15, #10 (Baseline/Compare), #6 (Hinweistext), dann P3.
4. Backup-Streaming/Resume (#22) nur wenn `--list-only` große Dateien zeigt.

---

## 6. Recherche: weitere freie SSH-Methoden ohne HU Tool / Bezahl-Tools

Frage des Auftraggebers: Gibt es außer dem HU Tool und externen (Bezahl-)Tools weitere Wege, SSH auf dem **originalen**
HU_NBT (QNX, F-Serie, nicht NBT Evo/MGU) freizuschalten? Recherche am 2026-12-05 über die einschlägigen
Community-Quellen (GitHub-Issues #49/#58, car1337-Thread, diverse Tuning-Blogs). Ergebnis: **kein vierter Mechanismus**
— alles ordnet sich den bekannten Methoden B/C/E zu.

| Route | Kosten | HU Tool nötig? | Key nötig? | Für Original-NBT? | Einordnung |
|---|---|---|---|---|---|
| **B — Tool32 `steuern_ssh_aktivieren`** | frei (BMW-Tools) | nein | **ja, Level-5/SecurityAccess** | Job auf 2022-Firmware meist nicht vorhanden (#49) | PRG-only über OBD laut Quelle „not possible … requires handshake with the unit using a level 5 key" |
| **C — HU Tool 2.6 USB-BIN** | frei | **ja** | nein | ja, verifiziert (#58) | der verifizierte freie Weg; Tool-Herkunft prüfen (Malware/Brick-Berichte) |
| **E — UART `syset`/`SYS_DEBUG`** | frei (nur USB-Serial-Adapter) | **nein** | **nein** | ja (community) | `sysetshell` → `setk SYS_DEBUG=0x01` → `store` → reboot, 115200 8N1; invasiv (Gehäuse auf), gemischte Erfolgsberichte (Boot-Loops, „NO SIGNAL", ein EEMC-Refill) |
| A — FeatureInstaller / flashxcode / TurboCode | **bezahlt** | nein | liefert den Key mit | ja | Code-Injektoren; außerhalb des „ohne Bezahl-Tool"-Rahmens |
| NBT-Evo `OPT_DEBUG`/`starter.cfg`-Unlocker, MGU/iDrive7-Debug-Image | teils frei | — | teils L5-Key | **nein (andere Plattform)** | nicht auf das originale HU_NBT übertragbar |

**Fazit:** Die einzige freie Methode ohne HU Tool **und** ohne Key ist die **UART-Konsole (E)** — invasiv, aber
schlüssel- und werkzeugunabhängig. Ohne Gehäuseöffnung bleibt für diese Firmware nur C (HU Tool) als verifizierter
freier Weg; B scheitert am fehlenden Job bzw. am L5-Key. Einen dokumentierten key-freien, nicht-invasiven, freien Weg
gibt es für diesen Softwarestand nicht. Details sind in `docs/SSH-ACTIVATION.md` (Methode E, Abschnitt „Are there
other free routes?") eingeflossen. Default-Passwörter/Logins wurden bewusst **nicht** übernommen.

Quellen: GitHub-Issues [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) und
[#58](https://github.com/JayJay3071/nbt-android-auto/issues/58); car1337-Thread „Open SSH for BMW NBT, NBT EVO unit";
Tuning-Blogs zur SSH-Freischaltung (CIC/NBT/NBT-Evo/MGU). Alles Nutzerberichte, nicht herstellerverifiziert.
