# Mac AI Memory Guard

**v0.1.0 – auf einem Apple-Silicon-Mac-Studio getestet.**

Das Tool prüft vor einem aufwendigen lokalen KI-Auftrag den Speicherdruck und einen vorsichtigen RAM-Schätzwert. Es führt ausschließlich lesende Systemabfragen durch, ändert keine Einstellungen, startet keine Modelle, reserviert keinen RAM und beendet keine Programme. Es braucht nur Python (ab 3.9 vorgesehen) und macOS-Systembefehle.

```bash
python3 memory_guard.py --budget-gib 28 --reserve-gib 8
```

Das Budget muss den zusätzlichen Spitzenbedarf des geplanten Auftrags einschließlich Kontext, Zwischenspeicher und Parallelbetrieb umfassen. 28 GiB und 8 GiB Reserve sind ein Beispiel, keine Modellmessung.

- **0 / PASS_HEURISTIC:** Die einfache RAM-Prüfung wurde bestanden, keine Startgarantie.
- **2 / BLOCK:** Speicherdruck oder geschätzter RAM-Spielraum reicht nicht.
- **3 / UNKNOWN:** Messung nicht verlässlich; nicht starten.
- **64:** Fehlerhafte Eingabe; keine Messung.

Standardmäßig zählen nur freie Speicherseiten. Das kann brauchbare Aufträge bewusst zu früh blockieren. Mit `--include-inactive` werden inaktive Seiten zusätzlich als Schätzwert gewertet. Sie sind nicht zwingend sofort frei. Jede Messung ist nur eine Momentaufnahme. Vor dem Modellstart frisch prüfen; zusätzlich Modell- und Workload-Anforderungen kontrollieren.

Ausgabe ist JSON auf stdout; keine Dateien werden geschrieben. Bei unklarer oder unerwarteter Ausgabe nicht starten. Offline-Tests:

```bash
python3 -m unittest discover -s tests -v
```

Die simulierten Tests und ein separater nativer Test auf macOS 27.2.1 mit Python 3.9.6 wurden durchgeführt. Details und Grenzen: [VALIDATION.md](VALIDATION.md). Intel-Macs und weitere macOS-Versionen sind noch nicht verifiziert.

Lizenz: MIT ([LICENSE](LICENSE)). [English README](README.md).
