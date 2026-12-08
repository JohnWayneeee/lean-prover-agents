import unittest

from orchestrator.finite_search import search


def op(name, *args): return {'op': name, 'args': list(args)}
def var(name): return {'var': name}


class FiniteSearchTests(unittest.TestCase):
    def test_even_sum(self):
        a, b = var('a'), var('b')
        claim = op('implies', op('and', op('even', a), op('even', b)), op('even', op('add', a, b)))
        result = search({'variables': {'a': 10, 'b': 10}, 'claim': claim})
        self.assertEqual((result['status'], result['checked']), ('exhausted', 121))

    def test_false_prime_hypothesis(self):
        claim = op('prime', op('add', var('n'), 1))
        result = search({'variables': {'n': 10}, 'claim': claim})
        self.assertEqual(result['status'], 'found')
        self.assertEqual(result['witness'], {'n': 0})

    def test_pascal_identity(self):
        n, k = var('n'), var('k')
        claim = op('eq', op('choose', op('add', n, 1), op('add', k, 1)), op('add', op('choose', n, k), op('choose', n, op('add', k, 1))))
        result = search({'variables': {'n': 10, 'k': 10}, 'claim': claim})
        self.assertEqual((result['status'], result['checked']), ('exhausted', 121))

    def test_budget(self):
        result = search({'variables': {'n': 10}, 'claim': op('eq', var('n'), var('n'))}, max_cases=3)
        self.assertEqual((result['status'], result['checked']), ('limit', 3))

    def test_rejects_bad_inputs(self):
        cases = [
            {'variables': {'n': 101}, 'claim': op('eq', var('n'), var('n'))},
            {'variables': {'n': 2}, 'claim': {'op': 'eval', 'args': ['__import__("os")']}},
            {'variables': {'n': 2}, 'claim': op('eq', var('missing'), 0)},
            {'variables': {'n': 2}, 'claim': op('and', 1, 0)},
            {'variables': {}, 'claim': op('eq', op('choose', 101, 2), 0)},
        ]
        for case in cases:
            with self.subTest(case=case): self.assertEqual(search(case)['status'], 'invalid')

    def test_excessive_depth_and_invalid_budget(self):
        expr = 1
        for _ in range(20): expr = op('add', expr, 1)
        self.assertEqual(search({'variables': {}, 'claim': op('eq', expr, 1)})['status'], 'invalid')
        self.assertEqual(search({'variables': {}, 'claim': op('eq', 1, 1)}, timeout=float('nan'))['status'], 'invalid')


if __name__ == '__main__': unittest.main()
