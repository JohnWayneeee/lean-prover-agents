"""Bounded declarative search for suggestions, never a proof of a theorem."""
from __future__ import annotations

import itertools
import math
import re
import time

_NAME = re.compile(r'[a-z][a-z0-9_]{0,15}\Z')
_ARITY = {'add': 2, 'choose': 2, 'even': 1, 'prime': 1, 'eq': 2, 'and': 2, 'implies': 2}
_MAX_VALUE = 1_000_000


def _validate(expr, names, budget, depth=0):
    budget[0] += 1
    if budget[0] > 128 or depth > 16: raise ValueError('expression too complex')
    if type(expr) is int:
        if not 0 <= expr <= _MAX_VALUE: raise ValueError('constant out of range')
        return 'nat'
    if not isinstance(expr, dict): raise ValueError('invalid expression')
    if set(expr) == {'var'}:
        if not isinstance(expr['var'], str) or expr['var'] not in names: raise ValueError('unknown variable')
        return 'nat'
    if set(expr) != {'op', 'args'}: raise ValueError('invalid expression fields')
    op, args = expr['op'], expr['args']
    if not isinstance(op, str) or op not in _ARITY or not isinstance(args, list) or len(args) != _ARITY[op]:
        raise ValueError('unsupported operation or arity')
    types = [_validate(item, names, budget, depth + 1) for item in args]
    expected = ['bool', 'bool'] if op in ('and', 'implies') else ['nat'] * len(args)
    if types != expected: raise ValueError('expression type mismatch')
    return 'nat' if op in ('add', 'choose') else 'bool'


def _evaluate(expr, env):
    if type(expr) is int: return expr
    if 'var' in expr: return env[expr['var']]
    op = expr['op']
    args = [_evaluate(arg, env) for arg in expr['args']]
    if op == 'add': result = args[0] + args[1]
    elif op == 'choose':
        n, k = args
        if n > 100: raise ValueError('choose argument exceeds safe bound')
        result = math.comb(n, k) if k <= n else 0
    elif op == 'even': return args[0] % 2 == 0
    elif op == 'prime':
        n = args[0]
        return n >= 2 and all(n % d for d in range(2, math.isqrt(n) + 1))
    elif op == 'eq': return args[0] == args[1]
    elif op == 'and': return args[0] and args[1]
    elif op == 'implies': return not args[0] or args[1]
    else: raise ValueError('unsupported operation')
    if result > _MAX_VALUE: raise ValueError('computed value out of range')
    return result


def search(spec, max_cases=1000, timeout=1.0):
    """Return a bounded witness suggestion; exhausted is not a proof.

    spec: {"variables": {"n": inclusive_max, ...}, "claim": expression}.
    Expressions are natural literals, {"var": name}, or {"op": name, "args": [...]}.
    """
    checked = 0
    def result(status, reason='', witness=None):
        return {'status': status, 'reason': reason, 'witness': witness, 'checked': checked}
    try:
        if not isinstance(spec, dict) or set(spec) != {'variables', 'claim'}: raise ValueError('invalid spec fields')
        variables = spec['variables']
        if not isinstance(variables, dict) or len(variables) > 4: raise ValueError('at most four variables are supported')
        if any(not isinstance(k, str) or not _NAME.fullmatch(k) or type(v) is not int or not 0 <= v <= 100 for k, v in variables.items()):
            raise ValueError('invalid variable or bound')
        if type(max_cases) is not int or not 1 <= max_cases <= 10_000: raise ValueError('invalid case budget')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 10: raise ValueError('invalid time budget')
        if _validate(spec['claim'], variables, [0]) != 'bool': raise ValueError('claim must be a proposition')
        deadline = time.monotonic() + timeout
        names = list(variables)
        for values in itertools.product(*(range(variables[name] + 1) for name in names)):
            if checked >= max_cases or time.monotonic() >= deadline: return result('limit', 'budget reached')
            env = dict(zip(names, values))
            holds = _evaluate(spec['claim'], env)
            checked += 1
            if not holds: return result('found', witness=env)
        return result('exhausted')
    except (ValueError, TypeError, RecursionError) as exc:
        return result('invalid', str(exc))
