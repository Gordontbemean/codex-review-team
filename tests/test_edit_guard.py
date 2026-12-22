"""Offline tests using only invented claims."""
from pathlib import Path
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_team.edit_guard import audit, main


def segment(before, after, name='P1'):
    return {'id': name, 'before': before, 'after': after}


class EditCheck(unittest.TestCase):
    def changed(self, before, after, key):
        result = audit({'segments': [segment(before, after)]})
        self.assertFalse(result['ok'], (before, after))
        self.assertIn(key, result['issues'][0]['checks'])

    def test_safe_edits(self):
        pairs = [
            ('We analyzed the colour of the samples.', 'We analysed the colour of the samples.'),
            ('A reduction of 8% was measured.', 'We measured a decrease of 8 per cent.'),
            ('We saw 9 µV at A0 [1].', 'We saw 9μV at A0 [1].'),
            ('The simulation suggests that noise might fall.', 'The simulated result suggests the noise may decrease.'),
            ('The output was not 1.21 mV.', "The output wasn’t 1.21 mV."),
        ]
        rows = [segment(a, b, str(i)) for i, (a, b) in enumerate(pairs)]
        self.assertEqual(audit({'segments': rows}), {'ok': True, 'issues': []})

    def test_io_reversal(self):
        self.changed('We saw 9 µV at A0 [1].', 'At the input, we saw 9μV at A0 [1].', 'roles')
        self.changed('The input was 10 mV and the output was 20 mV.',
                     'The output was 10 mV and the input was 20 mV.', 'roles')
        self.assertTrue(audit({'segments':[segment('The model predicted an output of 20.0 mV.',
            'The predicted output was 20.0 mV.')]})['ok'])

    def test_numbers_units_order(self):
        for a, b in [('2.50 Ah', '2.50 mAh'), ('2.50 kWh', '2.50 MWh'), ('2.50 dBm', '2.50 dBW'),
                     ('3.20 mV', '3.2 mV'), ('−0.2', '0.2'), ('10 µV', '10 mV'),
                     ('0.002 kΩ', '0.002 MΩ'), ('2 mg/kg', '2 mg/L'), ('5%', '5'),
                     ('8 kHz', '8 Hz'), ('p < 0.01', 'p > 0.01'), ('6 °C', '6 °F'),
                     ('1.5e-3', '1.5e+3'), ('3.1 ± 0.4', '3.1 + 0.4'), ('TP3', 'A3'),
                     ('Y (mV)', 'Y (V)'), ('in volts', 'in millivolts'), ('3 kg/m²', '3 kg/m³'),
                     ('5 mVpp', '5 Vpp'), ('3.1 mg/dL', '3.1 mg/L'),
                     ('from 7 to 5 mV', 'from 5 to 7 mV')]:
            with self.subTest(a=a):
                self.changed(a, b, 'numbers_units_references')

    def test_references(self):
        for a, b in [('[1–3]', '[2–3]'), ('[1] [2]', '[2] [1]'),
                     ('(Fox, 2013)', '(Roy, 2013)'), ('Fox (2013)', 'Roy (2013)'),
                     (r'\cite{Fox}', r'\cite{Roy}'), ('Fig. 2A', 'Fig. 2B'),
                     ('Table IV', 'Table VI'), ('10.1234/abc', '10.1234/xyz')]:
            self.changed(a, b, 'numbers_units_references')

    def test_claim_changes(self):
        for a, b, key in [('simulated', 'measured', 'source'), ('recorded', 'synthetic', 'source'),
                          ('did not increase', 'increased', 'negation'), ('no effect', 'effect', 'negation'),
                          ('higher', 'lower', 'direction'), ('decreased', 'increased', 'direction'),
                          ('may rise', 'rises', 'strength'), ('suggested', 'proved', 'strength'),
                          ('approximately 5', '5', 'strength'), ('some cases', 'all cases', 'strength'),
                          ('associated with', 'caused by', 'causality'),
                          ('1.52 V p-p', '1.52 V RMS', 'labels'),
                          ('raw 5, filtered 2', 'filtered 5, raw 2', 'labels')]:
            with self.subTest(a=a):
                self.changed(a, b, key)

    def test_each_claim_and_no_prose_in_result(self):
        rows = [segment('PRIVATE 1', 'PRIVATE 2'), segment('PRIVATE 2', 'PRIVATE 1', 'P2')]
        result = audit({'segments': rows})
        self.assertEqual([issue['id'] for issue in result['issues']], ['P1', 'P2'])
        self.assertNotIn('PRIVATE', str(result))

    def test_invalid_input(self):
        row = segment('a', 'b')
        for invalid in [None, {}, {'segments': []}, {'segments': [row, row]}, {'segments': [None]},
                        {'segments': [segment('a', '')]}, {'segments': [segment('a', 3)]},
                        {'segments': [segment('a', 'b', ' ')]}, {'segments': [row, segment('a', 'b', ' P1')]}]:
            with self.assertRaises(ValueError):
                audit(invalid)

    def test_cli(self):
        for row, status in [(segment('2.5 V', '2.5 V'), 0), (segment('5 mV', '5 V'), 1), (None, 2)]:
            out = StringIO()
            doc = json.dumps({'segments': [row]})
            with patch.object(sys, 'argv', ['edit_guard.py', 'dummy.json']), \
                    patch.object(Path, 'read_text', return_value=doc), redirect_stdout(out):
                self.assertEqual(main(), status)
                self.assertIs(json.loads(out.getvalue())['ok'], status == 0)

    def test_cli_rejects_ambiguous_fields(self):
        doc = '{"segments":[{"id":"P1","before":"5","after":"6","after":"5"}]}'
        with patch.object(Path, "read_text", return_value=doc), redirect_stdout(StringIO()):
            self.assertEqual(main(["edits.json"]), 2)


if __name__ == '__main__':
    unittest.main()
