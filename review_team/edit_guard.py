"""Conservative, offline comparison of paired English claims before and after editing.

Input: {"segments":[{"id":"P1","before":"...","after":"..."}]}. Pair one claim
at a time. Matching markers never prove equivalent meaning or source accuracy.
The caller must verify that all edits are present and match the final artefact.
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys
import unicodedata


def strict_loads(raw):
    """Reject ambiguous JSON records and non-finite numbers throughout the input."""
    def fields(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return result

    def finite(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("Non-finite JSON number")
        return parsed

    try:
        return json.loads(raw, object_pairs_hook=fields, parse_constant=finite, parse_float=finite)
    except RecursionError as exc:
        raise ValueError("Excessive JSON nesting") from exc


# Keep signs, significant zeros, prefixes and the order of amounts and citations.
_UNIT = (r'(?:[fpnuµmkMGT]?(?:Hz|Pa|Wh|Ah|W|V|A|F|Ω|J|N|H|K|s|g|mm\s?Hg|m|L|l|mol|eV|Ohm|S)'
         r'|°[CF]|dB(?:m|W|V|µV|FS)?|bpm|rpm|ppm|mmHg|min|hrs?|bit|bps|samples?|[mµnk]?V(?:pp|rms)|'
         r'(?i:millivolts?|volts?|microvolts?|kilohertz|hertz|milliseconds?|'
         r'seconds?|minutes?|hours?|days?|weeks?|years?|millilit(?:er|re)s?|'
         r'kilograms?|met(?:er|re)s?|millimet(?:er|re)s?|degrees?|fold))')
_YEAR = r'(?:19|20)\d{2}[a-z]?'
_POWER = r'(?:[²³]|\^-?\d+)?'
_MEASURE = _UNIT + _POWER + r'(?:\s*/\s*' + _UNIT + _POWER + r')?(?!\w)'
_FACT = re.compile(
    r'\[\s*\d+(?:\s*[,;-]\s*\d+)*\s*\]'                   # IEEE
    r'|\\(?:[a-zA-Z]*cite[a-zA-Z]*)(?:\[[^\]]*\])*\{[^}]+\}'
    r'|\([^()\n]*\b'+_YEAR+r'\b[^()\n]*\)'               # (Smith, 2025)
    r"|\b[A-Z][\w'-]*(?: et al\.?)?\s*(?:\("+_YEAR+r'\)|, '+_YEAR+r'\b)'
    r'|https?://[^\s<>]+|\b10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+'
    r'|(?i:\b(?:table|fig(?:ure)?\.?|appendix)\s+(?:[IVXLCDM]+|[A-Z]?\d+[A-Z]?|[A-Z])\b)'
    r'|\b[A-Za-z]+\d+[A-Za-z]*\b'                        # A0, TP4
    r'|(?:(?<=[(\[])|(?<=\bin ))'+_MEASURE+             # axis labels / units in prose
    r'|(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?'
    r'(?:\s*(?:%|‰|'+_MEASURE+r'))?'
    r'|[<>≤≥=≠≈±%‰]|[+-](?=\s*(?:\d|\.\d))'
)

# Keep marker order within each group, allowing normal English word-order changes
# across groups ("We measured a reduction" / "A decrease was measured").
_GROUPS = {
    'source': {
        'sim': r'simulat\w*|synthetic|emulat\w*',
        'model': r'model(?:led|ling|s|ed|ing)?|theoretic\w*|predict\w*',
        'bench': r'measur(?:e[sd]?|ing|ements?)|empiric\w*|experiment\w*|bench|physical\w*',
        'obs': r'observ\w*|record(?:ed|ing|ings)?',
    },
    'direction': {
        'up': r'increas\w*|rais\w*|rise[sn]?|rose|rising|higher|larger|greater|above|more|exceed\w*',
        'down': r'decreas\w*|reduc\w*|drop\w*|fall\w*|fell|lower\w*|smaller|less|below|declin\w*',
        'same': r'unchanged|equal\w*|identical|constant',
    },
    'negation': {'neg': r"no|not|never|none|neither|nor|without|cannot|\w+n['\u2019]t|fail(?:s|ed)?|lack\w*|insignificant"},
    'strength': {
        'possible': r'may|might|could|possibl[ey]|perhaps|potentially',
        'modal': r'can|would|should|will',
        'likely': r'likely|probably|presumably',
        'suggest': r'suggest\w*|appear\w*|seems?|indicat\w*',
        'estimate': r'approximat\w*|about|roughly|estimat\w*|nearly|around',
        'scope': r'only|limited|partly|partially|some|sometimes',
        'universal': r'always|all|every|completely|fully|eliminat\w*',
        'proof': r'prov(?:e[sdn]?|ing)|demonstrat\w*|confirm\w*|establish\w*|definitely|must',
    },
    'causality': {
        'relation': r'correlat\w*|associat\w*|linked|related',
        'cause': r'caus\w*|results? in|resulted in|result of|leads? to|led to|due to|because|attributed to',
    },
    'labels': {
        'raw': r'raw|unfiltered', 'filtered': r'filtered',
        'rms': r'rms|root[- ]mean[- ]square', 'peak': r'peak[- ]to[- ]peak|p-p',
        'control': r'control|baseline', 'treatment': r'treatment|intervention',
    },
}
_PATTERNS = {
    key: re.compile(r'\b(?:' + '|'.join('(?P<'+n+'>'+s+')' for n, s in rules.items()) + r')\b', re.I)
    for key, rules in _GROUPS.items()
}


def _markers(text):
    s = unicodedata.normalize('NFC', text).translate(str.maketrans('μ−–', 'µ--'))
    s = re.sub(r'\bper\s?cent\b', '%', s, flags=re.I)
    facts = [re.sub(r'\s+', '', m[0]).rstrip('.,') for m in _FACT.finditer(s)]
    markers = {key: [m.lastgroup for m in rule.finditer(s)] for key, rule in _PATTERNS.items()}
    markers['numbers_units_references'] = facts
    markers['roles'] = re.findall(r'\b(?:input|output)s?\b', s.casefold())
    # Consecutive language such as "the model predicts" describes one evidence source.
    sources = markers['source']
    markers['source'] = [v for i, v in enumerate(sources) if not i or v != sources[i-1]]
    return markers


def audit(data: dict) -> dict:
    """Return only segment IDs and flags. Never include the report text in logs."""
    rows = data.get('segments') if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError('Expected a nonempty segments array')
    seen, issues = set(), []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                                                for k in ('id', 'before', 'after')):
            raise ValueError(f'Expected nonempty id, before and after in segment {index}')
        name = row['id'].strip()
        if name in seen:
            raise ValueError(f'Duplicate id in segment {index}')
        seen.add(name)
        original, edited = _markers(row['before']), _markers(row['after'])
        changes = [key for key in original if original[key] != edited[key]]
        if changes:
            issues.append({'id': name, 'checks': changes})
    return {'ok': not issues, 'issues': issues}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path, help='UTF-8 JSON file of paired statements')
    args = parser.parse_args(argv)
    try:
        result = audit(strict_loads(args.file.read_text(encoding='utf-8-sig')))
    except (OSError, ValueError, RecursionError):
        print(json.dumps({'ok': False, 'error': 'Invalid or unreadable edit ledger'}))
        return 2
    print(json.dumps(result))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
