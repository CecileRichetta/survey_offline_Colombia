#!/usr/bin/env python3
"""
Merge the tablet (offline) data from SwitchDrive into the online server's
data files, so the partner dashboard (app_13) shows everything.

For Cécile, on the server only. Nothing here runs on the tablets.

    python3 importar_tablets.py            # dry run: shows what would be added
    python3 importar_tablets.py --apply    # does it
    python3 importar_tablets.py --setup    # once: connect rclone to SwitchDrive

Safe to run as often as you like:
- SwitchDrive is only READ. Nothing is ever deleted, there or here.
- Every server file is backed up before it is changed.
- Rows already on the server are never added twice. Running totals (NGO
  payments, treatment balance...) remember how much was already added
  from each tablet (data_internal/offline_import/ledger.json).

Base Python only (plus the rclone program, unless SwitchDrive is synced
to a local folder: see SWITCHDRIVE_DIR).
"""
import argparse
import csv
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Settings (edit here)
# ---------------------------------------------------------------------------
# First day of real fieldwork (YYYY-MM-DD). Uploads made before this day are
# training data and are ignored. Required for --apply (or pass --from).
FIELDWORK_START = None

# If SwitchDrive is synced to a folder on this server (SwitchDrive desktop
# client), put the path of the C4P_Data folder here and rclone is not used.
# Example: SWITCHDRIVE_DIR = '/home/cecile/SWITCHdrive/C4P_Data'
SWITCHDRIVE_DIR = None

# Otherwise rclone copies C4P_Data from SwitchDrive into INBOX (read-only
# on SwitchDrive). The remote is created once with --setup.
RCLONE_REMOTE = 'swdrive'
SWD_URL = 'https://drive.switch.ch/public.php/webdav/'
SWD_SHARE_TOKEN = 'oSnYi965MAQdHkH'          # same link as the tablets (config.sh)
INBOX = Path.home() / 'c4p_offline_inbox'    # outside the project: never served, never in git

# The oTree project = the folder of this script (or --project)
PROJECT = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# What goes where
# ---------------------------------------------------------------------------
# Files whose rows can be compared directly: a row is added only if the
# exact same row is not already in the server file.
ROW_FILES = {
    'interviews': 'data_internal/tracking/interviews.csv',
    'payoffs': 'data_internal/payoffs/payoffs.csv',
    'recall': 'data_internal/for_wave_2/recall.csv',
    'participant_wave_1': 'data_internal/for_wave_2/participant_wave_1.csv',
}
# Running totals kept by each tablet: only the increase since the last
# import is added. (target, key columns, value column, delimiter)
TOTAL_FILES = {
    'payment_ngo': ('data_internal/tracking/payment_ngo.csv',
                    ['ngo'], 'total', ','),
    'interviews_per_group': ('data_internal/tracking/interviews_per_group.csv',
                             ['supervisor_id', 'enumerator_id', 'group'], 'nb_interviews', ','),
    'treatment_balance': ('_static/data_external/treatment_balance.csv',
                          ['group_participant', 'etv', 'treatment_hope', 'side_UG', 'treatment_other'],
                          'nb_participant', ';'),
}
# Append-only file with no participant ID: only the rows after those
# already imported from that tablet are added.
COUNT_FILES = {
    'games_wave_1': 'data_internal/payoffs/games_wave_1.csv',
}
# Names (participant_label, participant_name) for the wave-2 name check
# online, taken from the tablets' recall files.
PID_CHECK = 'data_internal/for_wave_2/pid_check.csv'
# Kept in the inbox / on SwitchDrive only (not merged)
NOT_MERGED = {'otree_data', 'games_pilot', 'pid_check', 'paid'}

STATE = 'data_internal/offline_import'

CODE_RE = re.compile(r'^\d{4}$')
UPLOAD_RE = re.compile(r'^(\d{4}-\d{2}-\d{2}_\d{6})(_before_reset)?$')
FILE_RE = re.compile(r'^(?P<name>.+)_(?P<stamp>\d{4}-\d{2}-\d{2}_\d{6})\.csv$')
OLD_RE = re.compile(r'_old_\d{8}_\d{6}$')   # payoffs_old_<time> made by set_aside_if_old_header


def die(msg):
    print(f'ERROR: {msg}')
    sys.exit(1)


# ---------------------------------------------------------------------------
# CSV helpers (keep each server file's own encoding and line endings)
# ---------------------------------------------------------------------------
def file_format(path):
    """(encoding, line terminator) of an existing file, defaults otherwise."""
    if not path.exists():
        return 'utf-8', '\r\n'
    raw = path.read_bytes()
    enc = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else 'utf-8'
    first = raw.split(b'\n', 1)[0]
    return enc, ('\r\n' if first.endswith(b'\r') else '\n')


def read_rows(path, delimiter=','):
    """(header, rows as dicts). Missing or empty file -> (None, [])."""
    if not path.exists():
        return None, []
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        rows = list(reader)
        return reader.fieldnames, rows


def row_key(row, header):
    return tuple((row.get(c) or '').strip() for c in header)


def to_int(v):
    try:
        return int(float(str(v).strip() or 0))
    except ValueError:
        return 0


# ---------------------------------------------------------------------------
# Getting the data
# ---------------------------------------------------------------------------
def rclone(*args, **kw):
    return subprocess.run(['rclone', *args], text=True, **kw)


def setup_rclone():
    if not shutil.which('rclone'):
        die('rclone is not installed. Install it with:  sudo apt install rclone')
    version = rclone('version', capture_output=True).stdout.splitlines()
    print(f'Using {version[0] if version else "rclone (unknown version)"}')
    m = re.search(r'v(\d+)\.(\d+)', version[0] if version else '')
    if not m or (int(m.group(1)), int(m.group(2))) < (1, 55):
        die('this rclone is too old (1.55 or newer is needed). Update it with:\n'
            '  sudo apt remove rclone\n'
            '  sudo -v ; curl https://rclone.org/install.sh | sudo bash')
    print(f'Connecting rclone to the SwitchDrive C4P_Data link (remote "{RCLONE_REMOTE}").')
    pw = getpass.getpass('SwitchDrive link password (nothing is shown): ').strip()
    if not pw:
        die('empty password.')
    # Encode the password for the rclone config, and check it decodes back
    obscured = rclone('obscure', '-', input=pw + '\n', capture_output=True).stdout.strip()
    if rclone('reveal', obscured, capture_output=True).stdout.strip() != pw:
        obscured = rclone('obscure', pw, capture_output=True).stdout.strip()   # older rclone
    if not obscured or rclone('reveal', obscured, capture_output=True).stdout.strip() != pw:
        die('rclone could not encode the password. Update rclone: '
            'sudo -v ; curl https://rclone.org/install.sh | sudo bash')
    rclone('config', 'delete', RCLONE_REMOTE, capture_output=True)
    made = rclone('config', 'create', RCLONE_REMOTE, 'webdav', 'url', SWD_URL, 'vendor', 'owncloud',
                  'user', SWD_SHARE_TOKEN, 'pass', obscured, '--no-obscure', capture_output=True)
    if made.returncode:
        die('rclone could not save the connection:\n' + made.stderr.strip())
    test = rclone('lsd', f'{RCLONE_REMOTE}:', capture_output=True)
    if test.returncode:
        print('Could not reach SwitchDrive. rclone says:')
        print('\n'.join(test.stderr.strip().splitlines()[-8:]))
        die('see above. Run --setup again once it is fixed.')
    print('Connected. Folders on SwitchDrive:')
    print(test.stdout.rstrip())
    print('You can now run:  python3 importar_tablets.py')


def pull():
    """Copy C4P_Data from SwitchDrive into INBOX. Never deletes anything."""
    if not shutil.which('rclone'):
        die('rclone is not installed (sudo apt install rclone), or set SWITCHDRIVE_DIR.')
    remotes = rclone('listremotes', capture_output=True).stdout.split()
    if f'{RCLONE_REMOTE}:' not in remotes:
        die(f'No rclone remote "{RCLONE_REMOTE}" yet. Run once:  python3 importar_tablets.py --setup')
    INBOX.mkdir(parents=True, exist_ok=True)
    os.chmod(INBOX, 0o700)
    print(f'Copying new files from SwitchDrive to {INBOX} ...')
    # "copy" (not sync/move): SwitchDrive is only read, local files are never deleted
    r = rclone('copy', f'{RCLONE_REMOTE}:', str(INBOX), '--exclude', 'capacitacion/**')
    if r.returncode:
        die('rclone copy failed (internet? password changed? run --setup).')


def find_uploads(root, start):
    """[(stamp, code, folder)] of the real-fieldwork uploads, oldest first."""
    uploads, skipped_dirs, training = [], set(), 0
    for code_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        if not CODE_RE.match(code_dir.name):
            if code_dir.name != 'capacitacion':
                skipped_dirs.add(code_dir.name)
            continue
        for up in sorted(p for p in code_dir.iterdir() if p.is_dir()):
            m = UPLOAD_RE.match(up.name)
            if not m:
                skipped_dirs.add(f'{code_dir.name}/{up.name}')
                continue
            if start and m.group(1)[:10] < start:
                training += 1
                continue
            uploads.append((m.group(1), code_dir.name, up))
    uploads.sort(key=lambda u: (u[0], u[1]))
    return uploads, sorted(skipped_dirs), training


def files_in(upload_dir):
    """{kind: path} for one upload folder (kind = file name without the time)."""
    out = {}
    for f in sorted(upload_dir.glob('*.csv')):
        m = FILE_RE.match(f.name)
        if m:
            out.setdefault(OLD_RE.sub('', m.group('name')), []).append(f)
    return out


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------
class Plan:
    def __init__(self):
        self.append = {}       # target -> (header, [rows])
        self.rewrite = {}      # target -> (header, rows, delimiter)
        self.report = []       # lines for the summary
        self.warnings = []
        self.log = []          # (target, source, what)


def plan_row_files(uploads, ledger, plan):
    """interviews, payoffs, recall, participant_wave_1 (+ pid_check from recall)."""
    sources = ledger.setdefault('interview_sources', {})
    for kind, target in ROW_FILES.items():
        path = PROJECT / target
        header, rows = read_rows(path)
        seen = {row_key(r, header) for r in rows} if header else set()
        new = []
        for stamp, code, up in uploads:
            for f in files_in(up).get(kind, []):
                fh, frows = read_rows(f)
                if not fh:
                    continue
                if header is None:
                    header = fh
                extra = [c for c in fh if c and c not in header
                         and any((r.get(c) or '').strip() for r in frows)]
                if extra:
                    plan.warnings.append(f'{code}/{up.name}/{f.name}: columns {extra} do not exist '
                                         f'in the server file {target}. File skipped: check it by hand.')
                    continue
                added = 0
                for r in frows:
                    k = row_key(r, header)
                    if not any(k):
                        continue
                    if kind == 'interviews':
                        sources.setdefault('|'.join(k), code)
                    if k in seen:
                        continue
                    seen.add(k)
                    new.append({c: r.get(c, '') for c in header})
                    added += 1
                if added:
                    plan.log.append((target, f'{code}/{up.name}/{f.name}', f'+{added} rows'))
        if new:
            plan.append[target] = (header, new)
        plan.report.append(f'{target}: +{len(new)} rows')

    # Names for the online wave-2 check (pid_check.csv), from the new recall rows
    recall = plan.append.get(ROW_FILES['recall'])
    path = PROJECT / PID_CHECK
    header, rows = read_rows(path)
    header = header or ['participant_label', 'participant_name']
    known = {(r.get('participant_label') or '').strip() for r in rows}
    new = []
    for r in (recall[1] if recall else []):
        label = (r.get('participant_label') or '').strip()
        if label and label not in known:
            known.add(label)
            new.append({'participant_label': label, 'participant_name': r.get('participant_name', '')})
    if new:
        plan.append[PID_CHECK] = (header, new)
        plan.log.append((PID_CHECK, 'recall files', f'+{len(new)} names'))
    plan.report.append(f'{PID_CHECK}: +{len(new)} names')


def latest(uploads_of_code, kind):
    """Newest file of this kind for one tablet folder: (stamp, upload name, path)."""
    for stamp, up in reversed(uploads_of_code):
        fs = [f for f in files_in(up).get(kind, []) if '_old_' not in f.name]
        if fs:
            return stamp, up.name, fs[-1]
    return None


def plan_cumulative(uploads, ledger, plan, handovers, new_tablets):
    """Running totals and games_wave_1, one tablet folder at a time."""
    by_code = {}
    for stamp, code, up in uploads:
        by_code.setdefault(code, []).append((stamp, up))
    folders = ledger.setdefault('folders', {})
    sources = ledger.get('interview_sources', {})

    # Totals that will be written: start from the server files
    totals = {}
    for kind, (target, keys, val, delim) in TOTAL_FILES.items():
        header, rows = read_rows(PROJECT / target, delim)
        totals[kind] = [header or keys + [val], rows, False]
    games_new = []

    # Folders taken over from another code are done after that code
    order = sorted(by_code, key=lambda c: (c in handovers, c))
    for code in order:
        state = folders.get(code)
        is_new = state is None
        state = json.loads(json.dumps(state)) if state else {'accepted_sources': []}

        # Did this folder's files come from a tablet used before under another code?
        own = set()
        for stamp, up in by_code[code]:
            for f in files_in(up).get('interviews', []):
                h, rs = read_rows(f)
                own |= {'|'.join(row_key(r, h)) for r in rs} if h else set()
        foreign = {sources[k] for k in own if sources.get(k, code) != code} - {code}
        foreign -= set(state['accepted_sources'])
        if foreign:
            old = handovers.get(code)
            if is_new and old in foreign and old in folders and len(foreign) == 1:
                base = folders[old]
                for kind in list(TOTAL_FILES) + list(COUNT_FILES):
                    state[kind] = json.loads(json.dumps(base.get(kind, {} if kind in TOTAL_FILES else 0)))
                state['accepted_sources'].append(old)
                plan.report.append(f'tablet {code}: taken over from {old} (counted from where {old} stopped)')
            else:
                plan.warnings.append(
                    f'Folder {code} holds interviews first uploaded under {sorted(foreign)}: the tablet '
                    f'probably changed hands. Its running totals (NGO payments, treatment balance, '
                    f'interviews per group, games_wave_1) were NOT added, to avoid counting twice. '
                    f'If {code} took over the tablet of {sorted(foreign)[0]}, run again with '
                    f'--handover {code}={sorted(foreign)[0]}')
                continue

        changed = False
        for kind, (target, keys, val, delim) in TOTAL_FILES.items():
            last = latest(by_code[code], kind)
            if not last:
                continue
            _, up_name, f = last
            _, frows = read_rows(f, delim)
            current = {}
            for r in frows:
                k = '|'.join((r.get(c) or '').strip() for c in keys)
                current[k] = current.get(k, 0) + to_int(r.get(val))
            before = state.get(kind, {})
            if any(current.get(k, 0) < v for k, v in before.items()):
                if code in new_tablets:
                    before = {}
                    plan.report.append(f'tablet {code}: {kind} counted from zero (--new-tablet)')
                else:
                    plan.warnings.append(
                        f'{code}/{up_name}/{f.name}: some totals are LOWER than at the last import '
                        f'(new or cleaned tablet for this code?). Not added. If {code} now uses '
                        f'another, clean tablet, run again with --new-tablet {code}')
                    continue
            delta = {k: v - before.get(k, 0) for k, v in current.items() if v > before.get(k, 0)}
            if delta:
                header, rows, _ = totals[kind]
                for k, d in delta.items():
                    parts = k.split('|')
                    match = next((r for r in rows
                                  if [(r.get(c) or '').strip() for c in keys] == parts), None)
                    if match is None:
                        match = {c: '' for c in header}
                        match.update(dict(zip(keys, parts)))
                        match[val] = 0
                        rows.append(match)
                    match[val] = str(to_int(match.get(val)) + d)
                totals[kind][2] = True
                plan.log.append((target, f'{code}/{up_name}/{f.name}',
                                 '; '.join(f'{k} +{d}' for k, d in delta.items())))
            state[kind] = current
            changed = True

        for kind, target in COUNT_FILES.items():
            last = latest(by_code[code], kind)
            if not last:
                continue
            _, up_name, f = last
            _, frows = read_rows(f)
            before = state.get(kind, 0)
            if len(frows) < before:
                if code in new_tablets:
                    before = 0
                else:
                    plan.warnings.append(
                        f'{code}/{up_name}/{f.name}: fewer rows than at the last import. Not added. '
                        f'If {code} now uses another, clean tablet, run again with --new-tablet {code}')
                    continue
            if len(frows) > before:
                games_new.extend(frows[before:])
                plan.log.append((target, f'{code}/{up_name}/{f.name}', f'+{len(frows) - before} rows'))
            state[kind] = len(frows)
            changed = True

        if changed:
            state['last_upload'] = by_code[code][-1][1].name
            folders[code] = state

    for kind, (target, keys, val, delim) in TOTAL_FILES.items():
        header, rows, touched = totals[kind]
        if touched:
            plan.rewrite[target] = (header, rows, delim)
        if touched:
            total = sum(to_int(r.get(val)) for r in rows)
            plan.report.append(f'{target}: updated (new total {total})')
        else:
            plan.report.append(f'{target}: no change')
    for kind, target in COUNT_FILES.items():
        if games_new:
            header, _ = read_rows(PROJECT / target)
            header = header or list(games_new[0].keys())
            plan.append[target] = (header, [{c: r.get(c, '') for c in header} for r in games_new])
        plan.report.append(f'{target}: +{len(games_new)} rows')


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def write_all(plan, ledger):
    state_dir = PROJECT / STATE
    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    backup = state_dir / 'backups' / stamp
    n = 1
    while backup.exists():          # two runs in the same second: keep both backups
        n += 1
        backup = state_dir / 'backups' / f'{stamp}_{n}'
    targets = list(plan.append) + list(plan.rewrite)
    for t in targets:
        src = PROJECT / t
        if src.exists():
            dst = backup / t
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    for t, (header, rows) in plan.append.items():
        path = PROJECT / t
        path.parent.mkdir(parents=True, exist_ok=True)
        enc, eol = file_format(path)
        exists = path.exists() and path.stat().st_size > 0
        if exists:
            with open(path, 'rb') as f:
                f.seek(-1, os.SEEK_END)
                needs_eol = f.read(1) != b'\n'
        # append (the survey may be writing at the same time: never rewrite these files)
        with open(path, 'a', newline='', encoding='utf-8' if exists else enc) as f:
            if exists and needs_eol:
                f.write(eol)
            w = csv.DictWriter(f, fieldnames=header, lineterminator=eol, extrasaction='ignore')
            if not exists:
                w.writeheader()
            w.writerows(rows)

    for t, (header, rows, delim) in plan.rewrite.items():
        path = PROJECT / t
        path.parent.mkdir(parents=True, exist_ok=True)
        enc, eol = file_format(path)
        if t.endswith('payment_ngo.csv') and not path.exists():
            enc = 'utf-8-sig'      # as app_9 writes it
        if t.endswith('treatment_balance.csv'):
            eol = '\n'             # as app_6 writes it
        tmp = path.with_suffix('.import.tmp')
        with open(tmp, 'w', newline='', encoding=enc) as f:
            w = csv.DictWriter(f, fieldnames=header, delimiter=delim, lineterminator=eol,
                               extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)

    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / 'ledger.json.tmp'
    tmp.write_text(json.dumps(ledger, indent=1, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, state_dir / 'ledger.json')

    log = state_dir / 'import_log.csv'
    new_log = not log.exists()
    with open(log, 'a', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        if new_log:
            w.writerow(['imported_at', 'server_file', 'from_switchdrive', 'added'])
        for row in plan.log:
            w.writerow([stamp, *row])
    return backup if targets else None


# ---------------------------------------------------------------------------
def main():
    global PROJECT
    ap = argparse.ArgumentParser(description='Merge the tablet data from SwitchDrive into the server files.')
    ap.add_argument('--apply', action='store_true', help='write the changes (default: dry run)')
    ap.add_argument('--setup', action='store_true', help='connect rclone to SwitchDrive (once)')
    ap.add_argument('--no-pull', action='store_true', help='use the files already in the inbox')
    ap.add_argument('--from', dest='start', help='first fieldwork day YYYY-MM-DD (overrides FIELDWORK_START)')
    ap.add_argument('--project', help='oTree project folder (default: folder of this script)')
    ap.add_argument('--source', help='folder holding the C4P_Data contents (overrides SWITCHDRIVE_DIR)')
    ap.add_argument('--handover', action='append', default=[], metavar='NEW=OLD',
                    help='tablet of code OLD now used under code NEW')
    ap.add_argument('--new-tablet', action='append', default=[], metavar='CODE',
                    help='code CODE moved to another, clean tablet')
    a = ap.parse_args()

    if a.setup:
        setup_rclone()
        return
    if a.project:
        PROJECT = Path(a.project).expanduser().resolve()
    if not (PROJECT / 'settings.py').exists():
        die(f'{PROJECT} is not the oTree project (no settings.py). Put this script in the '
            f'project folder or use --project.')
    start = a.start or FIELDWORK_START
    if start and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', start):
        die('the fieldwork start must be written YYYY-MM-DD')
    handovers = {}
    for h in a.handover:
        new, _, old = h.partition('=')
        if not (CODE_RE.match(new) and CODE_RE.match(old)):
            die('--handover must look like 1234=5678 (new code=old code)')
        handovers[new] = old

    source = a.source or SWITCHDRIVE_DIR
    if source:
        root = Path(source).expanduser()
        if not root.is_dir():
            die(f'{root} does not exist')
    else:
        if not a.no_pull:
            pull()
        root = INBOX
        if not root.is_dir():
            die(f'{root} does not exist yet: run without --no-pull first')

    uploads, skipped, training = find_uploads(root, start)
    print()
    print(f'Tablet data: {root}')
    print(f'Server project: {PROJECT}')
    codes = sorted({c for _, c, _ in uploads})
    print(f'{len(uploads)} uploads from {len(codes)} tablets' +
          (f' (from {start}; {training} older uploads ignored as training)' if start else ''))
    if not start:
        days = sorted({s[:10] for s, _, _ in uploads})
        print('Upload days found: ' + (', '.join(days) or 'none'))
        print('Set FIELDWORK_START in the script (or use --from YYYY-MM-DD) so training uploads '
              'are ignored. Required for --apply.')
    if skipped:
        print('Not used (not a tablet upload folder): ' + ', '.join(skipped))

    ledger_path = PROJECT / STATE / 'ledger.json'
    ledger = json.loads(ledger_path.read_text(encoding='utf-8')) if ledger_path.exists() else {}
    plan = Plan()
    plan_row_files(uploads, ledger, plan)
    plan_cumulative(uploads, ledger, plan, handovers, set(a.new_tablet))

    print()
    for line in plan.report:
        print('  ' + line)
    for w in plan.warnings:
        print()
        print('WARNING: ' + w)
    print()
    nothing = not plan.append and not plan.rewrite
    if not a.apply:
        print('Dry run: nothing was written.' +
              ('' if nothing else ' Run again with --apply to add this to the server.'))
        return
    if not start:
        die('set FIELDWORK_START (or use --from YYYY-MM-DD) before --apply.')
    backup = write_all(plan, ledger)
    if nothing:
        print('Nothing new: the server already has everything.')
    else:
        print('Done. The dashboard shows the new data at its next refresh.')
        print(f'Backup of the files before this import: {backup}')


if __name__ == '__main__':
    main()
