from random import choices

from otree.api import *
import csv
import os
import shutil
import re
from functools import wraps
from pathlib import Path
from datetime import datetime, timezone, timedelta

doc = """
Final app 
- recall -> if no, debrief
- final thank you
"""


class C(BaseConstants):
    NAME_IN_URL = 'app_12_ESP'
    PLAYERS_PER_GROUP = None
    NUM_ROUNDS = 1
    TEMPLATE_DEBRIEF_FORM = '_static/texts_SPANISH/debrief_form.html'
    TZ_COLOMBIA = timezone(timedelta(hours=-5))
    PARTICIPATION_FEE = 30000
    #
    PLATFORM_PAYMENT_1 = [
        ("Daviplata", "Sí, Daviplata"),
        ("Nequi", "Sí, Nequi"),
        ("999", "No tengo ninguna de las dos, se girará a nombre de un tercero"),
    ]
    PLATFORM_PAYMENT_2 = [
        ("Daviplata", "Daviplata"),
        ("Nequi", "Nequi"),
    ]
    CONTACT_SOURCE = [
        (1, "Muestra cartográfica"),
        (2, "Referido de otro encuestado"),
        (3, "Líder o representante comunitario"),
        (4, "Institución (fuerza pública, educativa, gremio)")
    ]

# friend, family, colleague, former conscript with me (?)

class Subsession(BaseSubsession):
    pass


class Group(BaseGroup):
    pass


class Player(BasePlayer):
    payment_platform_1 = models.StringField(
        label="11.1. Para el pago de la compensación recibida por la encuesta y las actividades, "
              "le enviaremos el dinero de forma electrónica. ¿Cuenta usted con Nequi o Daviplata?",
        # phone number for payment
        choices=C.PLATFORM_PAYMENT_1,
        widget=widgets.RadioSelect,
        blank=False
    )
    payment_phone_1 = models.StringField(
        label="11.2 Indique el número de teléfono asociado a al que se le girará la compensación.",
        blank=True
    )
    payment_platform_2 = models.StringField(
        label="11.3 Indique si el tercero tiene su número de celular asociado a  Nequi o Daviplata",
        choices=C.PLATFORM_PAYMENT_2,
        widget=widgets.RadioSelect,
        blank=True
    )
    payment_phone_2 = models.StringField(
        label="11.4 Indique el número de teléfono del tercero asociado a [Nequi/Daviplata] al que se le girará la compensación.",
        blank=True
    )
    payment_name = models.StringField(
        label="11.5 Nombre exacto de como se encuentra suscrito el Daviplata, Nequi de quién recibirá el giro.",
        blank=False
    )
    id_number = models.StringField(
        label="11.6 Indíqueme el número de cédula de la persona que recibirá la compensación",
        blank=False
    )
    payment_address = models.StringField(
        label="11.7 Indíqueme dirección de residencia de la persona que recibirá la compensación",
        blank=False
    )
    recall_name = models.StringField(
        label="11.8 Por favor, indique su nombre completo para el recontacto.",
        blank=False
    )
    recall_phone_bi = models.IntegerField(
        label="11.9 ¿El número de teléfono para el recontacto es el mismo que nos dio para el pago de la compensación?",
        choices=[
            (1, "Sí"),
            (0, "No")
        ],
        widget=widgets.RadioSelect,
        blank=False
    )
    recall_phone_2 = models.StringField(
        label="11.10 Por favor, proporcione un número telefónico de contacto.",
        blank=True
    )
    recall_email = models.StringField(
        label="11.11 Por favor, proporcione una dirección de correo electrónico válida.",
        blank=False
    )
    recall_address = models.StringField(
        label="11.12 Por favor, proporcione una dirección geográfica para el recontacto a la fase II",
        blank=False
    )
    recall_other_phone_bi = models.IntegerField(
        label="11.13 ¿Desea darnos el número de teléfono de otra persona, por si el suyo ya no está activo cuando volvamos a contactarle?",
        # Do you wish to give someone else's number, in case yours is no longer active when we recontact you?
        choices=[
            (1, "Sí"),
            (0, "No")
        ],
        widget=widgets.RadioSelect,
        blank=False
    )
    recall_other_phone = models.StringField(
        label="11.14 Por favor, indique el número de teléfono de esa otra persona.",
        # Please enter the other person's phone number.
        blank=True
    )
    contact_source = models.IntegerField(
        label="11.15 Solo para el encuestador: ¿Cómo se contactó a la persona encuestada?",
        choices=C.CONTACT_SOURCE,
        widget=widgets.RadioSelect,
        blank=False
    )

# DECORATEUR
# VERSION SIMPLE ET ROBUSTE pour tes fonctions
def simple_safe_operation(func):
    """
    Version simple qui protège juste contre les crashes
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            print(f"Erreur dans {func.__name__}: {e}")
            # Log l'erreur mais ne crash pas le participant
            return None
    return wrapper

def set_aside_if_old_header(csv_file_path, fieldnames):
    """
    If an existing CSV has different columns (e.g. payoffs.csv created by an
    older version of the survey), rename it to <name>_old_<time>.csv so that
    new rows never end up under the wrong column names. Nothing is deleted.
    """
    if not csv_file_path.exists():
        return
    with open(csv_file_path, 'r', newline='', encoding='utf-8-sig') as f:
        header = next(csv.reader(f), None)
    if header is not None and header != fieldnames:
        stamp = datetime.now(C.TZ_COLOMBIA).strftime("%Y%m%d_%H%M%S")
        os.replace(csv_file_path,
                   csv_file_path.with_name(f"{csv_file_path.stem}_old_{stamp}.csv"))


@simple_safe_operation
def export_payoffs_headenumerator(player):
    participant = player.participant
    data_folder = Path("data_internal/payoffs")
    timestamp = datetime.now(C.TZ_COLOMBIA).strftime("%Y_%m_%d_%H:%M")
    csv_file_path = data_folder / "payoffs.csv"
    temp_file = csv_file_path.with_suffix('.tmp')

    if player.payment_platform_1 != "999":
        participant.payment_platform = player.payment_platform_1
        participant.payment_phone = player.payment_phone_1
        participant.payment_phone = clean_phone(participant.payment_phone)
    else:
        participant.payment_platform = player.payment_platform_2
        participant.payment_phone = player.payment_phone_2
        participant.payment_phone = clean_phone(participant.payment_phone)

    # Create directory if it doesn't exist
    data_folder.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        'participant_label', 'date_interview', 'payment_name',
        'payment_platform', 'payment_number',
        'id_number', 'payment_address',
        'participation_fee', 'payoff_games', 'total_compensation'
    ]
    new_row = {
        'participant_label': participant.label,
        'date_interview': timestamp,
        'payment_name': player.payment_name,
        'payment_platform': participant.payment_platform,
        'payment_number': participant.payment_phone,
        'id_number': player.id_number.strip(),
        'payment_address': player.payment_address.strip(),
        'participation_fee': participant.participation_fee,
        'payoff_games': participant.payoff_games,
        'total_compensation': participant.total_compensation
    }

    set_aside_if_old_header(csv_file_path, fieldnames)

    try:
        if csv_file_path.exists():
            # Copy original to temp, then append new row
            with open(csv_file_path, 'r', newline='') as original:
                with open(temp_file, 'w', newline='') as temp:
                    temp.write(original.read())
            with open(temp_file, 'a', newline='') as temp:
                writer = csv.DictWriter(temp, fieldnames=fieldnames)
                writer.writerow(new_row)
        else:
            # Create new file with header
            with open(temp_file, 'w', newline='') as temp:
                writer = csv.DictWriter(temp, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerow(new_row)

        # Replace original with temp
        os.replace(temp_file, csv_file_path)

        player.payment_phone_1 = "Anonymous"
        player.payment_phone_2 = "Anonymous"
        player.payment_platform_1 = "Anonymous"
        player.payment_platform_2 = "Anonymous"
        player.payment_name = "Anonymous"
        player.id_number = "Anonymous"
        player.payment_address = "Anonymous"
        participant.id_number = "Anonymous"
        participant.payment_address = "Anonymous"

    except Exception as e:
        if temp_file.exists():
            os.remove(temp_file)
        print(f"Erreur dans export_payoffs_headenumerator: {e}")
        raise e

def add_missing_csv_columns(csv_file_path, fieldnames):
    """
    If an existing CSV lacks some columns (e.g. recall.csv created before a new
    question was added), add them with empty values. All existing rows are kept.
    """
    with open(csv_file_path, 'r', newline='') as f:
        reader = csv.DictReader(f)
        existing = reader.fieldnames or []
        rows = list(reader)
    missing = [name for name in fieldnames if name not in existing]
    if not missing:
        return
    temp_file = csv_file_path.with_suffix('.upgrade.tmp')
    try:
        with open(temp_file, 'w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=existing + missing)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp_file, csv_file_path)
    finally:
        if temp_file.exists():
            os.remove(temp_file)


@simple_safe_operation
def export_recall(player):
    participant = player.participant
    data_folder = Path("data_internal/for_wave_2")
    csv_file_path = data_folder / "recall.csv"
    temp_file = csv_file_path.with_suffix('.tmp')
    # Create directory if it doesn't exist
    data_folder.mkdir(parents=True, exist_ok=True)

    if player.recall_phone_bi == 0:
        participant.recall_phone = player.recall_phone_2
        participant.recall_phone = clean_phone(participant.recall_phone)
    else:
        participant.recall_phone = participant.payment_phone
        participant.recall_phone = clean_phone(participant.recall_phone)

    try:
        new_data = {
            'participant_label': participant.label,
            'participant_name': player.recall_name,
            'participant_phone': participant.recall_phone,
            'participant_email': player.recall_email,
            'participant_address': player.recall_address,
            'participant_other_phone': (
                clean_phone(player.field_maybe_none('recall_other_phone'))
                if player.recall_other_phone_bi == 1 else ''
            )
        }

        # PROTECTION: Écrire dans temp d'abord
        if csv_file_path.exists():
            # Add any new column to a file created by an earlier version
            add_missing_csv_columns(csv_file_path, list(new_data.keys()))

            # Copier l'original vers temp
            shutil.copy2(csv_file_path, temp_file)

            # Ajouter la nouvelle ligne au temp
            with open(temp_file, 'a', newline='') as f:
                # Lire le header du fichier original pour l'ordre des colonnes
                with open(csv_file_path, 'r', newline='') as orig:
                    reader = csv.DictReader(orig)
                    fieldnames = reader.fieldnames

                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writerow(new_data)
        else:
            # Créer nouveau fichier dans temp
            fieldnames = list(new_data.keys())
            with open(temp_file, 'w', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerow(new_data)

        # Si tout va bien, remplacer l'original
        shutil.move(temp_file, csv_file_path)

        # Si tout va bien, effacer les données
        participant.recall_phone = "Anonymous"
        participant.payment_phone = "Anonymous"
        player.recall_name = "Anonymous"
        player.recall_email = "Anonymous"
        player.recall_address = "Anonymous"
        player.recall_other_phone = "Anonymous"

    except Exception as e:
        # Nettoyer le fichier temp en cas d'erreur
        if temp_file.exists():
            os.remove(temp_file)
        print(f"Erreur dans export_recall: {e}")
        raise e

def export_interviews_per_group(player):
    participant = player.participant
    data_folder = Path("data_internal/tracking")
    csv_file_path = data_folder / "interviews_per_group.csv"
    temp_file = csv_file_path.with_suffix('.tmp')

    data_folder.mkdir(parents=True, exist_ok=True)

    # .get(): 'sample' is never set in wave 2 (and in some wave-1 paths),
    # and reading an unset participant field crashes the page.
    group_label = f"grupo_{participant.vars.get('sample', 'NA')}"
    enumerator_id = participant.enumerator
    supervisor_id = participant.supervisor

    fieldnames = ['supervisor_id','enumerator_id', 'group', 'nb_interviews']

    try:
        rows = []
        found = False

        if csv_file_path.exists():
            # Read all existing rows
            with open(csv_file_path, mode='r', newline='', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row['supervisor_id'] == str(supervisor_id) and row['enumerator_id'] == str(enumerator_id) and row['group'] == group_label:
                        # Row exists: increment
                        row['nb_interviews'] = int(row['nb_interviews']) + 1
                        found = True
                    rows.append(row)

        if not found:
            # Row doesn't exist: add new one
            rows.append({
                'supervisor_id': supervisor_id,
                'enumerator_id': enumerator_id,
                'group': group_label,
                'nb_interviews': 1
            })

        # Write to temp file first
        with open(temp_file, mode='w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        # Atomically replace original with temp
        shutil.move(str(temp_file), str(csv_file_path))

    except Exception as e:
        if temp_file.exists():
            os.remove(temp_file)
        print(f"Error in export_interviews_per_group: {e}")
        raise e

TRACKING_FIELDS = [
    'participant_label', 'date_interview', 'wave',
    'city', 'sector', 'survey_origin',
    'supervisor_id', 'enumerator_id',
    'sample', 'military_binary', 'contact_source', 'completed'
]


def _write_tracking(rows=None, append_row=None):
    """Rewrite interviews.csv with `rows`, or append `append_row` (copy, then move)."""
    data_folder = Path("data_internal/tracking")
    csv_file_path = data_folder / "interviews.csv"
    temp_file = csv_file_path.with_suffix('.tmp')
    data_folder.mkdir(parents=True, exist_ok=True)
    try:
        if rows is not None:
            with open(temp_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=TRACKING_FIELDS, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(rows)
        elif csv_file_path.exists():
            shutil.copy2(csv_file_path, temp_file)
            with open(temp_file, 'a', newline='', encoding='utf-8') as f:
                csv.DictWriter(f, fieldnames=TRACKING_FIELDS).writerow(append_row)
        else:
            with open(temp_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=TRACKING_FIELDS)
                writer.writeheader()
                writer.writerow(append_row)
        shutil.move(str(temp_file), str(csv_file_path))
    except Exception as e:
        if temp_file.exists():
            os.remove(temp_file)
        raise e


@simple_safe_operation
def export_tracking(player):
    """
    One row per interview for the monitoring dashboard (app_13).
    NO personal data: only the pseudonymous participant code (used to match
    wave 1 and wave 2), place, team and design variables.

    Called on Page1_1 (the payment page, same moment as payoffs.csv and
    interviews_per_group.csv), so the interview counts even if the last page
    (Page3) is never submitted. Page3 then only adds contact_source
    (update_tracking_contact_source). Dropouts don't see Page1_1: their row
    is written on Page3, as before.
    """
    participant = player.participant
    pv = participant.vars
    config_name = player.session.config['name']
    if config_name.endswith('_w1'):
        wave = 1
    elif config_name.endswith('_w2'):
        wave = 2
    else:
        wave = ''
    date = datetime.now(C.TZ_COLOMBIA).strftime("%Y-%m-%d %H:%M")
    new_row = {
        'participant_label': participant.label or '',
        'date_interview': date,
        'wave': wave,
        'city': pv.get('city', ''),
        'sector': pv.get('sector', ''),
        'survey_origin': pv.get('survey_origin', ''),
        'supervisor_id': pv.get('supervisor', ''),
        'enumerator_id': pv.get('enumerator', ''),
        'sample': pv.get('sample', ''),
        'military_binary': pv.get('military_binary', ''),
        'contact_source': player.field_maybe_none('contact_source') or '',
        'completed': 0 if pv.get('dropout') else 1,
    }
    _write_tracking(append_row=new_row)
    pv['tracking_date'] = date


@simple_safe_operation
def update_tracking_contact_source(player):
    """Page3: add contact_source to the row written on Page1_1.
    No such row (dropout, or Page1_1 submitted before this version): append one, as before."""
    participant = player.participant
    date = participant.vars.get('tracking_date')
    csv_file_path = Path("data_internal/tracking/interviews.csv")
    if date and csv_file_path.exists():
        with open(csv_file_path, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        label = participant.label or ''
        for r in reversed(rows):
            if r.get('participant_label') == label and r.get('date_interview') == date:
                r['contact_source'] = player.field_maybe_none('contact_source') or ''
                _write_tracking(rows=rows)
                return
    export_tracking(player)


def format_cop(amount):
    """30000 -> 30.000 COP"""
    return f"{int(amount):,}".replace(',', '.') + " COP"

def clean_phone(raw):
    """Strip spaces, dashes, dots and parentheses, plus an optional +57 / 57 prefix."""
    digits = re.sub(r'[\s\-\.\(\)]', '', raw or '')
    if digits.startswith('+57'):
        digits = digits[3:]
    elif digits.startswith('57') and len(digits) == 12:
        digits = digits[2:]
    return digits

def is_mobile_co(raw):
    return re.fullmatch(r'3\d{9}', clean_phone(raw)) is not None

def is_phone_co(raw):
    # mobile (3XXXXXXXXX) or landline (60XXXXXXXX)
    return re.fullmatch(r'(3\d{9}|60\d{8})', clean_phone(raw)) is not None

def id_number_error_message(player, value):
    v = value.strip()
    if not v or not all(c in '0123456789' for c in v):
        return 'Por favor ingrese solo dígitos'

# PAGES
class Page1_1(Page):
    form_model = 'player'
    @staticmethod
    def get_form_fields(player):
        participant = player.participant
        # Wave 1: all fields including recall
        if participant.dropout is False and player.session.config['name'] == "session_C4P_SPANISH_w1":
            return [
                'payment_platform_1',
                'payment_phone_1',
                'payment_platform_2',
                'payment_phone_2',
                'payment_name',
                'id_number',
                'payment_address',
                'recall_name',
                'recall_phone_bi',
                'recall_phone_2',
                'recall_email',
                'recall_address',
                'recall_other_phone_bi',
                'recall_other_phone',
            ]
        # Wave 2: payment fields only
        elif participant.dropout is False and player.session.config['name'] == "session_C4P_SPANISH_w2":
            return [
                'payment_platform_1',
                'payment_phone_1',
                'payment_platform_2',
                'payment_phone_2',
                'payment_name',
                'id_number',
                'payment_address'
            ]
    @staticmethod
    def vars_for_template(player):
        return dict(
            is_wave1=player.session.config['name'] == "session_C4P_SPANISH_w1"
        )
    @staticmethod
    def before_next_page(player, timeout_happened):
        export_payoffs_headenumerator(player)
        if player.session.config['name'] == "session_C4P_SPANISH_w1":
            export_recall(player)   # recall questions only exist in wave 1
        else:
            player.participant.payment_phone = "Anonymous"
        export_interviews_per_group(player)
        export_tracking(player)   # here, not on Page3: the interview counts even if Page3 is never submitted
    @staticmethod
    def is_displayed(player):
        participant = player.participant
        return (not participant.dropout) and (
                player.session.config['name'] == "session_C4P_SPANISH_w1" or
                player.session.config['name'] == "session_C4P_SPANISH_w2"
        )
    @staticmethod
    def error_message(player, values):
        MSG_MOBILE = ('Por favor, indique un número de celular válido: '
                      '10 dígitos que empiezan por 3 (ej. 300 123 4567).')
        MSG_PHONE = ('Por favor, indique un número de teléfono válido: '
                     '10 dígitos (celular que empieza por 3, o fijo que empieza por 60).')
        p1 = values.get('payment_platform_1')
        if p1 and p1 != '999':
            if not (values.get('payment_phone_1') or '').strip():
                return 'Por favor, indique un número de teléfono.'
            if not is_mobile_co(values['payment_phone_1']):
                return MSG_MOBILE
        if p1 == '999':
            if not values.get('payment_platform_2'):
                return 'Por favor, elija una plataforma de pago.'
            if not (values.get('payment_phone_2') or '').strip():
                return 'Por favor, indique un número de teléfono.'
            if not is_mobile_co(values['payment_phone_2']):
                return MSG_MOBILE
        if values.get('recall_phone_bi') == 0:
            if not (values.get('recall_phone_2') or '').strip():
                return 'Por favor, indique un número de teléfono.'
            if not is_phone_co(values['recall_phone_2']):
                return MSG_PHONE
        if values.get('recall_other_phone_bi') == 1:
            if not (values.get('recall_other_phone') or '').strip():
                return 'Por favor, indique el número de teléfono de la otra persona.'
            if not is_phone_co(values['recall_other_phone']):
                return MSG_PHONE


class Page1_2(Page):
    pass
    @staticmethod
    def is_displayed(player):
        participant = player.participant
        return not participant.dropout

class Page2(Page):
    pass
    @staticmethod
    def is_displayed(player):
        participant = player.participant
        return (not participant.dropout) and (
                (player.session.config['name'] == "session_C4P_SPANISH_w2" and participant.treatment_hope == 1)
        )

class Page3(Page):
    form_model = 'player'
    form_fields = ["contact_source"]

    @staticmethod
    def vars_for_template(player):
        # Payment summary. Nothing to show if the person did not take part.
        pv = player.participant.vars
        if pv.get('dropout') or 'total_compensation' not in pv:
            return dict(show_payment=False)
        fee = pv['participation_fee']
        donation = C.PARTICIPATION_FEE - fee
        return dict(
            show_payment=True,
            games_cop=format_cop(pv['payoff_games']),
            fee_cop=format_cop(fee),
            full_fee_cop=format_cop(C.PARTICIPATION_FEE),
            donation_cop=format_cop(donation),
            has_donation=donation > 0,
            total_cop=format_cop(pv['total_compensation']),
        )

    @staticmethod
    def before_next_page(player, timeout_happened):
        update_tracking_contact_source(player)

page_sequence = [
    Page1_1,
    # Page1_2 removed: the earnings now appear in the summary on Page3
    Page2,
    Page3
]
