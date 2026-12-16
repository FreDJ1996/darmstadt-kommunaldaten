"""Offline-Prüfung der veröffentlichten JSON- und Markdown-Artefakte."""
from collections import Counter
import json
import re
import unittest

from scripts.extract_sdg_catalog import BETTER, DOC, JSON, MAPPING, SDG_META, markdown


DISTRIBUTION = [(5, 0), (2, 1), (7, 1), (5, 2), (2, 1), (2, 1), (2, 1),
                (5, 0), (3, 0), (3, 1), (13, 4), (3, 6), (1, 10), (1, 0),
                (3, 2), (5, 5), (0, 3)]
MISSING = [7, 20, 27, 46, 53, 65, 82, 86, 96]


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(JSON.read_text(encoding='utf-8'))
        cls.rows = cls.data['indicators']
        cls.doc = DOC.read_text(encoding='utf-8')

    def test_population(self):
        self.assertEqual([d['nr'] for d in self.rows], list(range(1, 101)))
        self.assertEqual(Counter(d['typ'] for d in self.rows), {'I': 62, 'II': 38})
        self.assertEqual(Counter(d['bnk_status'] for d in self.rows),
                         {'kern': 19, 'empfohlen': 41, 'none': 40})
        meta = self.data['meta']
        for field, value in dict(total_indicators=100, type_i_count=62, type_ii_count=38,
                                 bnk_core_count=19, bnk_recommended_count=41, deprecated_count=20,
                                 edition='4. Auflage (Dezember 2024)', doi='10.11586/2025065').items():
            self.assertEqual(meta[field], value)

    def test_sdgs(self):
        self.assertEqual([d['sdg'] for d in self.data['sdgs']], list(range(1, 18)))
        for s, expected in zip(self.data['sdgs'], DISTRIBUTION):
            types = Counter(d['typ'] for d in self.rows if d['sdg'] == s['sdg'])
            self.assertEqual((types['I'], types['II']), expected)
            self.assertEqual((s['type_i_count'], s['type_ii_count']), expected)
            self.assertEqual((s['title'], s['color']), SDG_META[s['sdg']])

    def test_wegweiser(self):
        mapped = [d for d in self.rows if d['wegweiser_id'] is not None]
        ids = [d['wegweiser_id'] for d in mapped]
        self.assertEqual(len(ids), 53)
        self.assertEqual(len(set(ids)), 53)
        self.assertEqual({d['nr']: d['wegweiser_id'] for d in mapped}, MAPPING)
        self.assertEqual({d['wegweiser_id']: d['better'] for d in mapped}, BETTER)
        self.assertTrue(all(d['typ'] == 'I' for d in mapped))
        self.assertEqual(self.rows[59]['sdg'], 11)
        self.assertEqual(self.rows[59]['wegweiser_id'], 255)
        self.assertEqual([d['nr'] for d in self.rows if d['typ'] == 'I' and d['wegweiser_id'] is None], MISSING)

    def test_fields(self):
        for d in self.rows:
            with self.subTest(nr=d['nr']):
                for key in ('name', 'definition', 'berechnung', 'funktion', 'v4_change_note'):
                    self.assertTrue(d[key].strip())
                self.assertRegex(d['unterziel'], rf"^{d['sdg']}\.")
                for target in d['secondary_sdgs']:
                    self.assertNotEqual(target['unterziel'], d['unterziel'])
                    self.assertRegex(target['unterziel'], rf"^{target['sdg']}\.")
                if d['typ'] == 'I':
                    for field in ('source_institution', 'source_spatial_level', 'source_period'):
                        self.assertTrue(d[field].strip())

    def test_changes(self):
        self.assertEqual(Counter(d['v4_change'] for d in self.rows),
                         dict(neu=2, aufstieg=7, abstieg=7, angepasst=13, unveraendert=71))
        old = self.data['deprecated']
        self.assertEqual(len(old), 20)
        self.assertEqual(len({d['name'] for d in old}), 20)
        for d in old:
            self.assertTrue(d['reason'].strip())
            self.assertRegex(d['unterziel'], rf"^{d['sdg']}\.")
            self.assertIn(d['previous_typ'], ('I', 'II'))

    def test_questionnaires(self):
        qs = self.data['index_questionnaires']
        self.assertEqual([q['nr'] for q in qs], [59, 69, 74, 81, 89, 95])
        self.assertEqual([q['item_count'] for q in qs], [15, 10, 10, 19, 11, 16])
        self.assertEqual(sum(len(q['items']) for q in qs), 81)
        for q in qs:
            d = self.rows[q['nr'] - 1]
            self.assertEqual((q['title'], q['sdg'], q['bnk_status'], d['typ']),
                             (d['name'], d['sdg'], d['bnk_status'], 'II'))
            self.assertEqual([i['item_nr'] for i in q['items']], list(range(1, q['item_count'] + 1)))
            for item in q['items']:
                self.assertTrue(item['text'].strip())
                self.assertIn('{item_nr}. {text}\n'.format(**item), self.doc)

    def test_markdown(self):
        self.assertEqual(self.doc, markdown(self.data))
        active, other = self.doc.split('## Typ-I-Indikatoren ohne Wegweiser-ID')
        missing, other = other.split('## Gestrichene Indikatoren')
        deprecated, questions = other.split('## Standardisierte Typ-II-Index-Fragebögen')
        def numbers(section):
            return list(map(int, re.findall(r'^\| (\d+) \|', section, re.M)))
        self.assertEqual(numbers(active), list(range(1, 101)))
        self.assertEqual(numbers(missing), MISSING)
        self.assertEqual(len(numbers(deprecated)), 20)
        self.assertEqual(questions.count('### Nr.'), 6)
        self.assertEqual(len(re.findall(r'^\d+\. ', questions, re.M)), 81)
