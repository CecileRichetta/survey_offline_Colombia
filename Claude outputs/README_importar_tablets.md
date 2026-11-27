# Importing the tablet data into the server (importar_tablets.py)

For the Geneva team, on the server only. Nothing changes on the tablets.

The script reads the tablet uploads in SwitchDrive (`C4P_Data/<code>/<date_time>/`)
and adds what is new to the server's data files, so the partner dashboard
(app_13) shows tablet and online interviews together.

## Install (once)

1. Copy `importar_tablets.py` into the oTree project folder on the server (next to `settings.py`).
2. Open the script and set `FIELDWORK_START = '2026-11-XX'` (first day of real interviews).
   Uploads made before that day are training data and are ignored.
3. Choose how the script gets the data:
   - **SwitchDrive synced to a folder on the server** (SwitchDrive desktop client): set
     `SWITCHDRIVE_DIR = '/path/to/C4P_Data'`. Nothing else is needed.
   - **Otherwise**, install rclone (`sudo apt install rclone`) and connect it once:
     `python3 importar_tablets.py --setup`. It asks for the same SwitchDrive link password
     as the tablets. The files are copied to `~/c4p_offline_inbox`, outside the project.
4. Add `data_internal/offline_import/` to the project's `.gitignore`.

## Use

```
cd ~/c4p_Colombia            # your project folder
python3 importar_tablets.py            # dry run: shows what would be added, writes nothing
python3 importar_tablets.py --apply    # adds it
```

Run it as often as you like. Running it twice never adds anything twice.

## What is merged

| Tablet file | Server file | How |
|---|---|---|
| interviews | `data_internal/tracking/interviews.csv` | rows not yet on the server |
| payoffs (+ `payoffs_old_*`) | `data_internal/payoffs/payoffs.csv` | rows not yet on the server (duplicates from failed uploads dropped) |
| recall | `data_internal/for_wave_2/recall.csv` | rows not yet on the server |
| recall (ID + name) | `data_internal/for_wave_2/pid_check.csv` | IDs not yet in the file, for the online wave-2 name check |
| participant_wave_1 | `data_internal/for_wave_2/participant_wave_1.csv` | rows not yet on the server |
| games_wave_1 | `data_internal/payoffs/games_wave_1.csv` | rows added since the last import from that tablet |
| payment_ngo | `data_internal/tracking/payment_ngo.csv` | increase of each NGO total since the last import |
| interviews_per_group | `data_internal/tracking/interviews_per_group.csv` | increase since the last import |
| treatment_balance | `_static/data_external/treatment_balance.csv` | increase since the last import |

Not merged: `otree_data_*` (oTree exports), the database copies in `*_before_reset`
folders, and anything in `capacitacion/`. They stay on SwitchDrive and in the inbox.

Note: merging `treatment_balance` means online randomisation now balances over tablet
and online interviews together.

## Safety

- SwitchDrive is only read (`rclone copy`, never `sync` or `move`). Nothing is deleted anywhere.
- Before each `--apply`, the server files are copied to
  `data_internal/offline_import/backups/<date_time>/`.
- `data_internal/offline_import/import_log.csv` lists what was added, from which upload.
- `data_internal/offline_import/ledger.json` remembers how much of each tablet's running
  totals was already added. **Don't delete it**, or the totals would be added again.
- The script only appends to files the survey writes, so it can run while oTree is running.
  If an interview finishes in the same instant, a row may be missed. The next run adds it back.

## Warnings and what to do

- **"the tablet probably changed hands"**: a folder holds interviews first uploaded under
  another code. Totals of that folder are not added until you confirm:
  `python3 importar_tablets.py --apply --handover NEW=OLD` (e.g. `--handover 3333=2222`).
- **"totals are LOWER than at the last import"**: the enumerator now uses another, clean
  tablet. Confirm with `python3 importar_tablets.py --apply --new-tablet 2222`.
- **"columns ... do not exist in the server file"**: that file has a different structure.
  It is skipped. Look at it by hand.

Both flags only act when their warning appears, so leaving them in the command is harmless.
