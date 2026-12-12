"""Per-person attention contracts and evidence-based review (director skills 1.2.0).

The model observes the picture. Code compares its structured observations with the intended targets; it does not
pretend to understand arbitrary prose in ``shows``. Legacy skill snapshots do not opt into this contract.
"""
import hashlib
import json
import re

SCHEMA = 'attention-v1'
FIELDS = ('attention_targets', 'attention_intents')
MODES = ('direct_gaze', 'task_attention', 'contextual', 'intentional_away')
BASES = ('eyes', 'head_body', 'interaction', 'none')
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}\Z')


def enabled(skill):
    return skill.has('shared/attention-control.md')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf8')).hexdigest()


def _text(value, limit=400):
    return ' '.join(value.split())[:limit] if isinstance(value, str) else ''


def _id(value):
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def clean_plan(row, known_characters=()):
    """Validate targets and one intent for each visible named person. Never silently drop a required field."""
    targets, intents = row.get('attention_targets'), row.get('attention_intents')
    if not isinstance(targets, list) or not isinstance(intents, list) or len(targets) > 48 or len(intents) > 32:
        raise ValueError('attention_targets and attention_intents must be lists')
    catalog = {}
    for target in targets:
        if (not isinstance(target, dict) or not _id(target.get('id')) or target['id'] in catalog
                or target['id'].casefold() == 'camera'):
            raise ValueError('attention target ID is invalid or duplicated')
        if target.get('type') not in ('person', 'screen', 'object', 'environment'):
            raise ValueError('invalid attention target type')
        description, position = _text(target.get('description')), _text(target.get('position'), 160)
        if not description or not position:
            raise ValueError('attention targets need a description and a position, including offscreen when appropriate')
        catalog[target['id']] = dict(id=target['id'], type=target['type'], description=description, position=position)
    visible = set(row.get('characters') or [])
    known = set(known_characters)
    by_person = {}
    for intent in intents:
        if not isinstance(intent, dict) or not _id(intent.get('character_id')):
            raise ValueError('invalid attention character ID')
        who = intent['character_id']
        extra = who.startswith('extra_') and (catalog.get(who) or {}).get('type') == 'person'
        if who in by_person or (who not in visible and not extra):
            raise ValueError('attention subject is duplicated or is not a visible person')
        if known and who not in known and not extra:
            raise ValueError('attention subject is absent from the character bible')
        target, mode = intent.get('target_id'), intent.get('mode')
        if not _id(target) or target not in catalog or mode not in MODES:
            raise ValueError('attention intent needs a catalog target and a valid mode')
        allowed = intent.get('allowed_target_ids', [])
        if not isinstance(allowed, list) or len(allowed) > 8 or any(not _id(t) or t not in catalog for t in allowed):
            raise ValueError('allowed attention targets must reference the same catalog')
        allowed = list(dict.fromkeys(allowed))
        reason = _text(intent.get('reason'))
        if mode in ('contextual', 'intentional_away') and (len(reason) < 20 or not allowed):
            raise ValueError('attention exceptions require a specific story reason and explicit alternate targets')
        if mode == 'intentional_away' and target in allowed:
            raise ValueError('an intentionally avoided target cannot also be an allowed target')
        if mode in ('direct_gaze', 'task_attention') and allowed:
            raise ValueError('alternate targets require a contextual or intentional_away mode')
        by_person[who] = dict(character_id=who, target_id=target, mode=mode, reason=reason, allowed_target_ids=allowed)
    if visible - by_person.keys() or (row.get('people_count', 0) and not by_person):
        raise ValueError('attention intent missing for a visible person')
    if len(by_person) > row.get('people_count', len(by_person)):
        raise ValueError('more attention subjects than visible people')
    if 0 < row.get('people_count', 0) <= 4 and len(by_person) != row['people_count']:
        raise ValueError('every person in a small interaction needs an intent; identify unnamed participants as extra_<n>')
    if row.get('people_count') == 0 and (catalog or by_person):
        raise ValueError('a people-free plan uses empty attention lists')
    return {'attention_targets': list(catalog.values()), 'attention_intents': list(by_person.values())}


def assess(plan, review):
    """pass/fail/uncertain from the contract and actual observations, independently of the model's ok flag.

    A missing/invalid observation and a self-reported prose/structure contradiction get one targeted recheck.
    Valid but insufficient visual evidence stays uncertain; it is not a request for a blind GPU redraw.
    """
    result = {'status': 'uncertain', 'problems': [], 'observed_attention': [], 'needs_recheck': False,
              'description_consistency': review.get('description_consistency')}

    def problem(text, recheck=False):
        result['problems'].append(text)
        result['needs_recheck'] |= recheck

    try:
        contract = clean_plan(plan or {})
    except (ValueError, TypeError):
        problem('Attention plan is missing or invalid; it cannot be approved.', False)
        return result
    catalog = {t['id']: t for t in contract['attention_targets']}
    intents = {i['character_id']: i for i in contract['attention_intents']}
    rows = review.get('observed_attention')
    if not isinstance(rows, list) or len(rows) > 32:
        problem('Per-person attention observations are missing or invalid.', True)
        return result
    if review.get('description_consistency') != 'consistent':
        problem('The picture description and attention observations have not been confirmed consistent.', True)
    observations = {}
    for row in rows:
        if not isinstance(row, dict):
            problem('Malformed attention observation.', True)
            continue
        who, target, basis, consistency = (row.get(k) for k in ('character_id', 'observed_target_id', 'evidence_basis', 'consistency'))
        evidence = _text(row.get('evidence'))
        excluded = row.get('excluded_target_ids', [])
        if (not _id(who) or who not in intents or who in observations or 'observed_target_id' not in row or
                (target is not None and (not _id(target) or target not in catalog and target != 'camera')) or
                basis not in BASES or consistency not in ('aligned', 'misaligned', 'uncertain') or not evidence or
                not isinstance(excluded, list) or len(excluded) > 48 or
                any(not _id(t) or t not in catalog for t in excluded) or target is not None and target in excluded):
            problem('Unknown, duplicated or incomplete attention observation.', True)
            continue
        observations[who] = dict(character_id=who, observed_target_id=target, evidence_basis=basis,
                                 consistency=consistency, evidence=evidence, excluded_target_ids=list(dict.fromkeys(excluded)))
    result['observed_attention'] = list(observations.values())
    statuses = []
    for who, intent in intents.items():
        observed = observations.get(who)
        if observed is None:
            problem(f'{who}: attention observation is missing.', True)
            statuses.append('uncertain')
            continue
        target, basis, consistency = (observed[k] for k in ('observed_target_id', 'evidence_basis', 'consistency'))
        enough = basis == 'eyes' if intent['mode'] == 'direct_gaze' else basis in ('eyes', 'head_body')
        allowed = set(intent['allowed_target_ids'])
        if intent['mode'] != 'intentional_away':
            allowed.add(intent['target_id'])
        if enough and consistency != 'uncertain' and allowed.issubset(observed['excluded_target_ids']):
            statuses.append('fail')
            problem(f'{who}: visual evidence rules out every permitted attention target: {", ".join(sorted(allowed))}.')
        elif not enough or target is None or consistency == 'uncertain':
            statuses.append('uncertain')
            problem(f'{who}: the available visual evidence cannot establish the intended attention.')
        elif target not in allowed:
            statuses.append('fail')
            problem(f'{who}: looks toward {target}, expected {", ".join(sorted(allowed))}.')
        elif consistency == 'misaligned':
            statuses.append('uncertain')
            problem(f'{who}: the reported target and attention consistency contradict each other.', True)
        else:
            statuses.append('pass')
    if review.get('description_consistency') != 'consistent':
        result['status'] = 'uncertain'  # unresolved observations cannot establish a definite attention defect
    elif 'fail' in statuses:
        result['status'] = 'fail'
    elif 'uncertain' in statuses or result['problems']:
        result['status'] = 'uncertain'
    else:
        result['status'] = 'pass'  # empty observations and intents are valid in a people-free picture
    return result


def contract_key(plan):
    """Bind review and motion to the same semantic contract, not just to the same image bytes."""
    return fingerprint({k: (plan or {}).get(k) for k in ('characters', 'people_count', *FIELDS)})
