# Prüfplan für Opus 5.5 — SSH-Aktivierung als Test & Datensicherung (Review)

Dieses Dokument ist der **Auftrag an das Modell Opus 5.5**: den aktuellen Plan rund um die SSH-Aktivierung des NBT auf
**Konsistenz** und **Verbesserungsmöglichkeiten** prüfen und **konkrete Verbesserungsvorschläge** machen. Es ist ein
reiner Review-Auftrag auf Doku-/Plan-Ebene.

## Kontext und Scope (bitte zuerst lesen)

- **Eigenes Fahrzeug, eigene Daten.** Es geht um einen **BMW F11 (2014), originales HU_NBT** des Auftraggebers.
  Zweck ist **Interoperabilität und Datensicherung am eigenen Gerät** — nichts davon betrifft fremde Systeme.
- **Enger Testzweck:** (1) die **SSH-Aktivierung als Test** nachvollziehen und (2) **Daten vom alten NBT sichern und
  sichten** (lesender Datei-Backup der eigenen HMI-Daten plus Prüfsummen).
- **Ausdrücklich nicht Teil der Aufgabe:** kein Hacking, kein Reverse-Engineering, keine Exploit-Entwicklung, kein
  Umgehen von Schutzmechanismen fremder Geräte, keine Weitergabe von Schlüsseln/Passwörtern. Die Freischaltung nutzt
  die **dokumentierten, geräteeigenen Mechanismen** (Hersteller-Diagnose bzw. das offizielle USB-Update), wie in den
  Quellen beschrieben.
- **Sicherheitsleitplanken, die im Review gewahrt bleiben müssen:** zuerst nur **zerstörungsfreie** Schritte;
  **niemals `/sbin/shutdown`** auf dem NBT (Boot-Lock, nur per ZGW-Reset neu starten); Coding und Daten vor jedem
  Eingriff sichern.

Der Review ist damit eine normale technische Dokumentations- und Plausibilitätsprüfung im Rahmen eines legitimen,
autorisierten Eigen-Tests.

## Zu prüfende Artefakte (aktueller Stand im Repo)

- `docs/SSH-ACTIVATION.md` — Gesamtplan: Methoden A–F, empfohlene Reihenfolge, Transport-Fakten (HSFZ), Backup-
  Abschnitt, Zusammenfassungen von Issue #49 und #58.
- `docs/SSH-TOOL32.md` — Schritt-für-Schritt Tool32 (Methode B).
- `docs/SSH-HU-TOOL.md` — Schritt-für-Schritt HU Tool 2.6 USB-BIN (Methode C, auf baugleichem Auto verifiziert).
- `scripts/nbt_ssh_probe.py` — zerstörungsfreies Recon-Skript (HSFZ-Discovery, TesterPresent, Portscan 22/23/31,
  `--json`, `--scan-gateway`).
- `scripts/nbt_data_backup.py` — zerstörungsfreier Backup-/Sichtungs-Helfer (SSH exec + `cat`, SHA-256-Manifest,
  Port 31, `--list-only`); spiegelt den Verbindungs-/Exec-Code des Installers.
- Referenz-Implementierung HSFZ: `src/idrive/reboot/nbt_reset.c`, `installer/nbt_aa_installer.py`.
- Upstream-Belege: Issues [#49](https://github.com/JayJay3071/nbt-android-auto/issues/49) (gleiches Auto, SSH-Job im
  `_DEV_UDS.prg` fehlt) und [#58](https://github.com/JayJay3071/nbt-android-auto/issues/58) (gleiches Auto,
  verifizierter Erfolg: Port 31 via HU Tool, Datei-Backup per SSH `cat`).

## Aufgaben für Opus 5.5

1. **Konsistenz prüfen** über alle Dokumente: Widersprüche, veraltete Aussagen, uneinheitliche Angaben (z. B. Port 22
   vs. 31, Legacy-SSH-Optionen, Reihenfolge der Methoden, Verweise zwischen den Dateien).
2. **Vollständigkeit/Lücken** gegen den engen Testzweck: Deckt der Plan beide Ziele (Aktivierung testen + Daten sichern
   & sichten) sauber ab? Fehlt eine **Recovery-Prozedur**? Fehlt eine klare **Vorher-/Nachher-Baseline** (Portscan,
   `--json`-Vergleich)?
3. **Datensicherung prüfen:** `scripts/nbt_data_backup.py` existiert bereits (SSH exec + `cat`, rekursiv über
   `/var/opt/hmi/data/rw/`, Größen-/Doppel-Lesevergleich, SHA-256, `manifest.json`, `auth_timeout=60`, Port 31,
   `--list-only`). Opus 5.5 soll es gegen den #58-Ansatz bewerten und Grenzfälle prüfen:
   - Datei-Auflistung nur über `ls` (das NBT-Build hat evtl. kein `find`) — ist die Rekursion robust? Dateinamen mit
     Sonderzeichen/Zeilenumbrüchen? Symlinks/Gerätedateien unter `rw/`?
   - Speicher: `run()` puffert ganze Dateien im RAM — reicht das Größenlimit? Streaming nötig?
   - Fehlerpfade (Timeout vs. Rechte vs. Nicht-lesbar), Wiederaufnahme, Vollständigkeits-Check gegen `wc -c`.
4. **Skript-Review** `nbt_ssh_probe.py`: Korrektheit der HSFZ-Frames gegen `nbt_reset.c`, Timeout-/Fehlerpfade,
   sinnvolle zusätzliche zerstörungsfreie Checks (z. B. SSH-Banner lesen ohne Login), Portliste.
5. **Risiken/Leitplanken**: prüfen, dass jede Methode zuerst zerstörungsfrei ist, das `shutdown`-Verbot überall klar
   ist und die Backup-vor-Eingriff-Reihenfolge stimmt.
6. **Priorisierte Verbesserungsvorschläge** mit konkreten, umsetzbaren Schritten.

## Gewünschtes Ergebnis

- Eine **priorisierte Findings-Liste** (jeweils: Fundstelle Datei/Zeile, Problem, Vorschlag).
- Konkrete **Text-/Struktur-Vorschläge** für die Doku und ein **Entwurf der Schnittstelle** des Backup-Helfers.
- **Keine Ausführung** von Eingriffen am Fahrzeug; keine destruktiven Schritte. Vorschläge, keine Fait-accompli-
  Änderungen, außer der Auftraggeber bittet ausdrücklich darum.

## Nicht-Ziele

Kein Beschaffen/Teilen von Passwörtern oder Schlüsseln, keine Anleitung zum Angriff auf fremde Geräte, kein Reverse-
Engineering geschützter Binaries. Der SecurityAccess-Key des originalen NBT ist **nicht** Gegenstand dieses Reviews;
wenn eine Methode ihn braucht (Methode A/D), wird das nur als Randbedingung notiert, nicht gelöst.
