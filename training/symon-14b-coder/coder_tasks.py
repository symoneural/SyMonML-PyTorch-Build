"""Deterministic verification challenges, ladder specs, FIM span builders, and packed caches."""

from __future__ import annotations

import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import tiktoken
import torch

RUNG_DIR = Path(__file__).resolve().parent
TRAINING_ROOT = RUNG_DIR.parent
LADDER_PATH = RUNG_DIR / "ladder.json"

FIM_PREFIX = "<|fim_prefix|>"
FIM_SUFFIX = "<|fim_suffix|>"
FIM_MIDDLE = "<|fim_middle|>"
CODE_SEP = "\n<|endoftext|>\n"

UNIT_TEST_TASKS: list[dict[str, str]] = [
    {
        "id": "sum_even",
        "prompt": "User: Write a Python function `sum_even(nums: list[int]) -> int` returning the sum of even integers.\nAssistant:\n",
        "code": "def sum_even(nums: list[int]) -> int:\n    return sum(x for x in nums if x % 2 == 0)\n",
        "tests": "assert sum_even([1,2,3,4,5,6]) == 12\nassert sum_even([]) == 0\nassert sum_even([-2,3,-4]) == -6\n",
    },
    {
        "id": "clamp_val",
        "prompt": "User: Write Python `clamp(v: float, lo: float, hi: float) -> float`.\nAssistant:\n",
        "code": "def clamp(v: float, lo: float, hi: float) -> float:\n    return max(lo, min(hi, v))\n",
        "tests": "assert clamp(5, 0, 10) == 5\nassert clamp(-3, 0, 10) == 0\nassert clamp(42, 0, 10) == 10\n",
    },
    {
        "id": "fim_binary_search",
        "prompt": f"{FIM_PREFIX}def binary_search(arr: list[int], target: int) -> int:\n    lo, hi = 0, len(arr) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n{FIM_SUFFIX}    return -1\n{FIM_MIDDLE}",
        "code": "        if arr[mid] == target:\n            return mid\n        if arr[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n",
        "tests": (
            "def binary_search(arr: list[int], target: int) -> int:\n"
            "    lo, hi = 0, len(arr) - 1\n"
            "    while lo <= hi:\n"
            "        mid = (lo + hi) // 2\n"
            "{COMPLETION}"
            "    return -1\n"
            "assert binary_search([1,3,5,7,9], 5) == 2\n"
            "assert binary_search([1,3,5,7,9], 4) == -1\n"
        ),
    },
    {
        "id": "fim_ring_mean",
        "prompt": f"{FIM_PREFIX}def moving_avg(vals: list[float]) -> float:\n    if not vals:\n        return 0.0\n{FIM_SUFFIX}\n{FIM_MIDDLE}",
        "code": "    return sum(vals) / len(vals)",
        "tests": (
            "def moving_avg(vals: list[float]) -> float:\n"
            "    if not vals:\n"
            "        return 0.0\n"
            "{COMPLETION}\n"
            "assert moving_avg([]) == 0.0\n"
            "assert abs(moving_avg([2.0, 4.0, 6.0]) - 4.0) < 1e-9\n"
        ),
    },
    {
        "id": "two_sum",
        "prompt": "User: Write Python `two_sum(nums: list[int], target: int) -> tuple[int, int]` returning sorted indices summing to target.\nAssistant:\n",
        "code": (
            "def two_sum(nums: list[int], target: int) -> tuple[int, int]:\n"
            "    seen = {}\n"
            "    for i, x in enumerate(nums):\n"
            "        if target - x in seen:\n"
            "            return (seen[target - x], i)\n"
            "        seen[x] = i\n"
            "    raise ValueError('no match')\n"
        ),
        "tests": "assert two_sum([2, 7, 11, 15], 9) == (0, 1)\nassert two_sum([3, 2, 4], 6) == (1, 2)\n",
    },
    {
        "id": "merge_intervals",
        "prompt": "User: Write Python `merge_intervals(spans: list[tuple[int, int]]) -> list[tuple[int, int]]` merging overlapping intervals.\nAssistant:\n",
        "code": (
            "def merge_intervals(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:\n"
            "    if not spans:\n        return []\n"
            "    out = []\n"
            "    for s, e in sorted(spans):\n"
            "        if not out or s > out[-1][1]:\n"
            "            out.append((s, e))\n"
            "        else:\n"
            "            out[-1] = (out[-1][0], max(out[-1][1], e))\n"
            "    return out\n"
        ),
        "tests": "assert merge_intervals([(1,3),(2,6),(8,10)]) == [(1,6),(8,10)]\nassert merge_intervals([]) == []\n",
    },
    {
        "id": "flatten_nested",
        "prompt": "User: Write Python `flatten(items: list) -> list` recursively flattening nested lists.\nAssistant:\n",
        "code": (
            "def flatten(items: list) -> list:\n"
            "    out = []\n"
            "    for x in items:\n"
            "        if isinstance(x, list):\n"
            "            out.extend(flatten(x))\n"
            "        else:\n"
            "            out.append(x)\n"
            "    return out\n"
        ),
        "tests": "assert flatten([1, [2, [3, 4], 5], []]) == [1, 2, 3, 4, 5]\nassert flatten([]) == []\n",
    },
    {
        "id": "camel_to_snake",
        "prompt": "User: Write Python `camel_to_snake(name: str) -> str` converting CamelCase to snake_case.\nAssistant:\n",
        "code": (
            "def camel_to_snake(name: str) -> str:\n"
            "    out = []\n"
            "    for i, ch in enumerate(name):\n"
            "        if ch.isupper() and i > 0 and not name[i - 1].isupper():\n"
            "            out.append('_')\n"
            "        out.append(ch.lower())\n"
            "    return ''.join(out)\n"
        ),
        "tests": "assert camel_to_snake('SymonCoder') == 'symon_coder'\nassert camel_to_snake('simple') == 'simple'\n",
    },
    {
        "id": "parse_kv_pairs",
        "prompt": "User: Write Python `parse_kv(line: str) -> dict[str, str]` parsing space-separated `k=v` pairs.\nAssistant:\n",
        "code": (
            "def parse_kv(line: str) -> dict[str, str]:\n"
            "    res = {}\n"
            "    for part in line.split():\n"
            "        if '=' in part:\n"
            "            k, v = part.split('=', 1)\n"
            "            res[k] = v\n"
            "    return res\n"
        ),
        "tests": "assert parse_kv('a=1 b=two c=3') == {'a':'1','b':'two','c':'3'}\nassert parse_kv('') == {}\n",
    },
    {
        "id": "run_length_encode",
        "prompt": "User: Write Python `rle(s: str) -> list[tuple[str, int]]` returning run-length encoded characters.\nAssistant:\n",
        "code": (
            "def rle(s: str) -> list[tuple[str, int]]:\n"
            "    if not s:\n        return []\n"
            "    out = [[s[0], 1]]\n"
            "    for ch in s[1:]:\n"
            "        if ch == out[-1][0]:\n            out[-1][1] += 1\n"
            "        else:\n            out.append([ch, 1])\n"
            "    return [(c, n) for c, n in out]\n"
        ),
        "tests": "assert rle('aaabbc') == [('a',3),('b',2),('c',1)]\nassert rle('') == []\n",
    },
    {
        "id": "balanced_parens",
        "prompt": "User: Write Python `is_balanced(s: str) -> bool` checking `()`, `[]`, `{}` nesting.\nAssistant:\n",
        "code": (
            "def is_balanced(s: str) -> bool:\n"
            "    pairs = {')': '(', ']': '[', '}': '{'}\n"
            "    st = []\n"
            "    for ch in s:\n"
            "        if ch in '([{':\n            st.append(ch)\n"
            "        elif ch in pairs:\n"
            "            if not st or st.pop() != pairs[ch]:\n                return False\n"
            "    return not st\n"
        ),
        "tests": "assert is_balanced('{[()]}') is True\nassert is_balanced('{[(])}') is False\nassert is_balanced('') is True\n",
    },
    {
        "id": "matrix_transpose",
        "prompt": "User: Write Python `transpose(mat: list[list[int]]) -> list[list[int]]`.\nAssistant:\n",
        "code": "def transpose(mat: list[list[int]]) -> list[list[int]]:\n    return [list(row) for row in zip(*mat)] if mat else []\n",
        "tests": "assert transpose([[1,2,3],[4,5,6]]) == [[1,4],[2,5],[3,6]]\nassert transpose([]) == []\n",
    },
    {
        "id": "prime_sieve",
        "prompt": "User: Write Python `primes_up_to(n: int) -> list[int]` returning all primes <= n.\nAssistant:\n",
        "code": (
            "def primes_up_to(n: int) -> list[int]:\n"
            "    if n < 2:\n        return []\n"
            "    p = [True] * (n + 1)\n"
            "    p[0] = p[1] = False\n"
            "    for i in range(2, int(n ** 0.5) + 1):\n"
            "        if p[i]:\n"
            "            for j in range(i * i, n + 1, i):\n                p[j] = False\n"
            "    return [i for i, ok in enumerate(p) if ok]\n"
        ),
        "tests": "assert primes_up_to(13) == [2, 3, 5, 7, 11, 13]\nassert primes_up_to(1) == []\n",
    },
    {
        "id": "top_k_frequent",
        "prompt": "User: Write Python `top_k(nums: list[int], k: int) -> list[int]` returning k most frequent items.\nAssistant:\n",
        "code": (
            "def top_k(nums: list[int], k: int) -> list[int]:\n"
            "    from collections import Counter\n"
            "    return [x for x, _ in Counter(nums).most_common(k)]\n"
        ),
        "tests": "assert set(top_k([1,1,1,2,2,3], 2)) == {1, 2}\nassert top_k([], 2) == []\n",
    },
    {
        "id": "toposort_dag",
        "prompt": "User: Write Python `has_cycle(n: int, edges: list[tuple[int, int]]) -> bool` detecting cycles in a directed graph.\nAssistant:\n",
        "code": (
            "def has_cycle(n: int, edges: list[tuple[int, int]]) -> bool:\n"
            "    adj = [[] for _ in range(n)]\n"
            "    indeg = [0] * n\n"
            "    for u, v in edges:\n        adj[u].append(v)\n        indeg[v] += 1\n"
            "    q = [i for i in range(n) if indeg[i] == 0]\n"
            "    seen = 0\n"
            "    while q:\n"
            "        u = q.pop()\n        seen += 1\n"
            "        for v in adj[u]:\n            indeg[v] -= 1\n            if indeg[v] == 0:\n                q.append(v)\n"
            "    return seen != n\n"
        ),
        "tests": "assert has_cycle(3, [(0,1),(1,2)]) is False\nassert has_cycle(2, [(0,1),(1,0)]) is True\n",
    },
    {
        "id": "gcd_lcm",
        "prompt": "User: Write Python `gcd_lcm(a: int, b: int) -> tuple[int, int]` returning `(gcd, lcm)`.\nAssistant:\n",
        "code": (
            "def gcd_lcm(a: int, b: int) -> tuple[int, int]:\n"
            "    import math\n"
            "    g = math.gcd(a, b)\n"
            "    return (g, 0 if g == 0 else abs(a * b) // g)\n"
        ),
        "tests": "assert gcd_lcm(12, 18) == (6, 36)\nassert gcd_lcm(7, 5) == (1, 35)\n",
    },
    {
        "id": "dedup_preserve_order",
        "prompt": "User: Write Python `unique_ordered(items: list) -> list` removing duplicates while preserving order.\nAssistant:\n",
        "code": "def unique_ordered(items: list) -> list:\n    return list(dict.fromkeys(items))\n",
        "tests": "assert unique_ordered([3, 1, 3, 2, 1]) == [3, 1, 2]\nassert unique_ordered([]) == []\n",
    },
    {
        "id": "sliding_max",
        "prompt": "User: Write Python `sliding_max(nums: list[int], k: int) -> list[int]` returning max per window of size k.\nAssistant:\n",
        "code": (
            "def sliding_max(nums: list[int], k: int) -> list[int]:\n"
            "    if not nums or k <= 0:\n        return []\n"
            "    return [max(nums[i:i+k]) for i in range(len(nums) - k + 1)]\n"
        ),
        "tests": "assert sliding_max([1,3,-1,-3,5,3,6,7], 3) == [3,3,5,5,6,7]\n",
    },
    {
        "id": "fim_quicksort_partition",
        "prompt": f"{FIM_PREFIX}def partition(arr: list[int], lo: int, hi: int) -> int:\n    pivot = arr[hi]\n    i = lo\n{FIM_SUFFIX}    arr[i], arr[hi] = arr[hi], arr[i]\n    return i\n{FIM_MIDDLE}",
        "code": "    for j in range(lo, hi):\n        if arr[j] <= pivot:\n            arr[i], arr[j] = arr[j], arr[i]\n            i += 1\n",
        "tests": (
            "def partition(arr: list[int], lo: int, hi: int) -> int:\n"
            "    pivot = arr[hi]\n    i = lo\n"
            "{COMPLETION}"
            "    arr[i], arr[hi] = arr[hi], arr[i]\n    return i\n"
            "a = [3, 7, 2, 5, 4]\n"
            "p = partition(a, 0, 4)\n"
            "assert all(x <= a[p] for x in a[:p]) and all(x >= a[p] for x in a[p+1:])\n"
        ),
    },
    {
        "id": "fim_retry_backoff",
        "prompt": f"{FIM_PREFIX}def backoff_delay(attempt: int, base: float = 0.5, cap: float = 16.0) -> float:\n{FIM_SUFFIX}\n{FIM_MIDDLE}",
        "code": "    return min(cap, base * (2 ** max(0, attempt)))",
        "tests": (
            "def backoff_delay(attempt: int, base: float = 0.5, cap: float = 16.0) -> float:\n"
            "{COMPLETION}\n"
            "assert backoff_delay(0) == 0.5\n"
            "assert backoff_delay(2) == 2.0\n"
            "assert backoff_delay(10) == 16.0\n"
        ),
    },
    {
        "id": "lru_cache_class",
        "prompt": "User: Write Python `class LRUCache` supporting `get(key: int) -> int` (-1 if missing) and `put(key: int, value: int) -> None` in O(1).\nAssistant:\n",
        "code": (
            "from collections import OrderedDict\n\n"
            "class LRUCache:\n"
            "    def __init__(self, capacity: int) -> None:\n"
            "        self.cap = max(0, capacity)\n"
            "        self.od: OrderedDict[int, int] = OrderedDict()\n\n"
            "    def get(self, key: int) -> int:\n"
            "        if key not in self.od:\n"
            "            return -1\n"
            "        self.od.move_to_end(key)\n"
            "        return self.od[key]\n\n"
            "    def put(self, key: int, value: int) -> None:\n"
            "        if self.cap == 0:\n"
            "            return\n"
            "        if key in self.od:\n"
            "            self.od.move_to_end(key)\n"
            "        elif len(self.od) >= self.cap:\n"
            "            self.od.popitem(last=False)\n"
            "        self.od[key] = value\n"
        ),
        "tests": (
            "c = LRUCache(2)\nc.put(1, 10)\nc.put(2, 20)\nassert c.get(1) == 10\n"
            "c.put(3, 30)\nassert c.get(2) == -1\nassert c.get(3) == 30\n"
        ),
    },
    {
        "id": "edit_distance_dp",
        "prompt": "User: Write Python `edit_distance(a: str, b: str) -> int` returning Levenshtein distance using DP.\nAssistant:\n",
        "code": (
            "def edit_distance(a: str, b: str) -> int:\n"
            "    dp = list(range(len(b) + 1))\n"
            "    for i, ca in enumerate(a, 1):\n"
            "        prev, dp[0] = dp[0], i\n"
            "        for j, cb in enumerate(b, 1):\n"
            "            cur = dp[j]\n"
            "            if ca == cb:\n"
            "                dp[j] = prev\n"
            "            else:\n"
            "                dp[j] = 1 + min(prev, dp[j], dp[j - 1])\n"
            "            prev = cur\n"
            "    return dp[-1]\n"
        ),
        "tests": "assert edit_distance('horse', 'ros') == 3\nassert edit_distance('intention', 'execution') == 5\nassert edit_distance('', 'abc') == 3\n",
    },
    {
        "id": "dijkstra_shortest",
        "prompt": "User: Write Python `shortest_paths(n: int, edges: list[tuple[int, int, int]], src: int) -> dict[int, int]` using Dijkstra.\nAssistant:\n",
        "code": (
            "import heapq\n\n"
            "def shortest_paths(n: int, edges: list[tuple[int, int, int]], src: int) -> dict[int, int]:\n"
            "    adj: list[list[tuple[int, int]]] = [[] for _ in range(n)]\n"
            "    for u, v, w in edges:\n"
            "        adj[u].append((v, w))\n"
            "    dist = {src: 0}\n"
            "    pq = [(0, src)]\n"
            "    while pq:\n"
            "        d, u = heapq.heappop(pq)\n"
            "        if d > dist.get(u, 10**18):\n"
            "            continue\n"
            "        for v, w in adj[u]:\n"
            "            nd = d + w\n"
            "            if nd < dist.get(v, 10**18):\n"
            "                dist[v] = nd\n"
            "                heapq.heappush(pq, (nd, v))\n"
            "    return dist\n"
        ),
        "tests": "assert shortest_paths(4, [(0,1,4),(0,2,1),(2,1,2),(1,3,1)], 0) == {0:0, 2:1, 1:3, 3:4}\n",
    },
    {
        "id": "eval_rpn",
        "prompt": "User: Write Python `eval_rpn(tokens: list[str]) -> int` evaluating Reverse Polish Notation with integer division truncated toward zero.\nAssistant:\n",
        "code": (
            "def eval_rpn(tokens: list[str]) -> int:\n"
            "    st: list[int] = []\n"
            "    for tok in tokens:\n"
            "        if tok in {'+', '-', '*', '/'}:\n"
            "            b, a = st.pop(), st.pop()\n"
            "            if tok == '+': st.append(a + b)\n"
            "            elif tok == '-': st.append(a - b)\n"
            "            elif tok == '*': st.append(a * b)\n"
            "            else: st.append(int(a / b))\n"
            "        else:\n"
            "            st.append(int(tok))\n"
            "    return st[-1]\n"
        ),
        "tests": "assert eval_rpn(['2','1','+','3','*']) == 9\nassert eval_rpn(['4','13','5','/','+']) == 6\nassert eval_rpn(['10','6','9','3','+','-11','*','/','*','17','+','5','+']) == 22\n",
    },
    {
        "id": "longest_valid_parens",
        "prompt": "User: Write Python `longest_valid_parens(s: str) -> int` returning length of longest well-formed `()` substring.\nAssistant:\n",
        "code": (
            "def longest_valid_parens(s: str) -> int:\n"
            "    st = [-1]\n"
            "    best = 0\n"
            "    for i, ch in enumerate(s):\n"
            "        if ch == '(':\n"
            "            st.append(i)\n"
            "        else:\n"
            "            st.pop()\n"
            "            if not st:\n"
            "                st.append(i)\n"
            "            else:\n"
            "                best = max(best, i - st[-1])\n"
            "    return best\n"
        ),
        "tests": "assert longest_valid_parens('(()') == 2\nassert longest_valid_parens(')()())') == 4\nassert longest_valid_parens('') == 0\n",
    },
    {
        "id": "bugfix_binary_search",
        "prompt": "User: Fix the infinite-loop bug in `lower_bound(nums: list[int], target: int) -> int` returning first index `i` where `nums[i] >= target`:\n```python\ndef lower_bound(nums, target):\n    lo, hi = 0, len(nums) - 1\n    while lo < hi:\n        mid = (lo + hi + 1) // 2\n        if nums[mid] >= target:\n            hi = mid\n        else:\n            lo = mid\n    return lo\n```\nAssistant:\n",
        "code": (
            "def lower_bound(nums: list[int], target: int) -> int:\n"
            "    lo, hi = 0, len(nums)\n"
            "    while lo < hi:\n"
            "        mid = (lo + hi) // 2\n"
            "        if nums[mid] >= target:\n"
            "            hi = mid\n"
            "        else:\n"
            "            lo = mid + 1\n"
            "    return lo\n"
        ),
        "tests": "assert lower_bound([1,2,2,4], 2) == 1\nassert lower_bound([1,2,4], 5) == 3\nassert lower_bound([], 1) == 0\n",
    },
    {
        "id": "fim_spiral_order",
        "prompt": f"{FIM_PREFIX}def spiral_order(mat: list[list[int]]) -> list[int]:\n    if not mat:\n        return []\n    res = []\n    top, bot, left, right = 0, len(mat) - 1, 0, len(mat[0]) - 1\n{FIM_SUFFIX}    return res\n{FIM_MIDDLE}",
        "code": (
            "    while top <= bot and left <= right:\n"
            "        res.extend(mat[top][left : right + 1]); top += 1\n"
            "        for r in range(top, bot + 1): res.append(mat[r][right])\n"
            "        right -= 1\n"
            "        if top <= bot:\n"
            "            res.extend(mat[bot][left : right + 1][::-1]); bot -= 1\n"
            "        if left <= right:\n"
            "            for r in range(bot, top - 1, -1): res.append(mat[r][left])\n"
            "            left += 1\n"
        ),
        "tests": (
            "def spiral_order(mat: list[list[int]]) -> list[int]:\n"
            "    if not mat:\n        return []\n"
            "    res = []\n"
            "    top, bot, left, right = 0, len(mat) - 1, 0, len(mat[0]) - 1\n"
            "{COMPLETION}\n    return res\n"
            "assert spiral_order([[1,2,3],[4,5,6],[7,8,9]]) == [1,2,3,6,9,8,7,4,5]\n"
        ),
    },
    {
        "id": "fim_token_bucket",
        "prompt": f"{FIM_PREFIX}class TokenBucket:\n    def __init__(self, rate: float, cap: float) -> None:\n        self.rate = rate\n        self.cap = cap\n        self.tokens = cap\n{FIM_SUFFIX}        self.tokens -= cost\n        return True\n{FIM_MIDDLE}",
        "code": (
            "    def allow(self, dt: float, cost: float = 1.0) -> bool:\n"
            "        self.tokens = min(self.cap, self.tokens + max(0.0, dt) * self.rate)\n"
            "        if self.tokens < cost:\n"
            "            return False\n"
        ),
        "tests": (
            "class TokenBucket:\n    def __init__(self, rate: float, cap: float) -> None:\n"
            "        self.rate = rate\n        self.cap = cap\n        self.tokens = cap\n"
            "{COMPLETION}        self.tokens -= cost\n        return True\n"
            "tb = TokenBucket(1.0, 2.0)\nassert tb.allow(0.0, 2.0) is True\nassert tb.allow(0.5, 1.0) is False\nassert tb.allow(1.0, 1.0) is True\n"
        ),
    },
]


def load_ladder() -> dict[str, Any]:
    return json.loads(LADDER_PATH.read_text(encoding="utf-8"))


def get_rung_spec(rung_id: str) -> dict[str, Any]:
    ladder = load_ladder()
    for item in ladder["rungs"]:
        if item["id"] == rung_id:
            return item
    valid = [r["id"] for r in ladder["rungs"]]
    raise KeyError(f"Unknown Symon-Coder rung {rung_id!r}. Valid rungs: {valid}")


def build_fim_example(text: str, rng: random.Random) -> tuple[str, str] | None:
    """Convert raw instruction/code text into a deterministic <fim_prefix/suffix/middle> pair."""
    if len(text) < 40:
        return None
    n = len(text)
    split1 = rng.randint(max(8, int(n * 0.15)), max(12, int(n * 0.45)))
    split2 = rng.randint(min(n - 8, split1 + 8), max(split1 + 10, int(n * 0.85)))
    prefix, middle, suffix = text[:split1], text[split1:split2], text[split2:]
    if not middle.strip():
        return None
    prompt = f"{FIM_PREFIX}{prefix}{FIM_SUFFIX}{suffix}{FIM_MIDDLE}"
    return prompt, middle


def evaluate_python_verifier(code_snippet: str, test_harness: str, timeout_sec: float = 2.0) -> float:
    """Run generated Python snippet against unit tests in an isolated subprocess; return [-0.5, 1.0]."""
    cleaned = code_snippet.replace("<|endoftext|>", "").strip("\r")
    if not cleaned.strip():
        return -0.5
    fence = re.search(r"```(?:python)?\n(.*?)```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)

    if "{COMPLETION}" in test_harness:
        script = test_harness.replace("{COMPLETION}", cleaned + "\n")
    else:
        script = f"{cleaned}\n\n{test_harness}\n"

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fh:
        fh.write(script)
        script_path = Path(fh.name)
    try:
        res = subprocess.run(
            [sys.executable, "-I", str(script_path)],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return 1.0 if res.returncode == 0 else -0.25
    except subprocess.TimeoutExpired:
        return -0.5
    except Exception:
        return -0.5
    finally:
        script_path.unlink(missing_ok=True)


def pack_examples_to_blocks(
    examples: list[dict[str, torch.Tensor]],
    ctx_len: int,
    *,
    pad_token: int = 50256,
    allow_empty: bool = False,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Pack variable-length (x, y) pairs greedily into dense (N, ctx_len) Tensor-Core blocks."""
    blocks_x: list[torch.Tensor] = []
    blocks_y: list[torch.Tensor] = []
    cur_x: list[torch.Tensor] = []
    cur_y: list[torch.Tensor] = []
    cur_len = 0
    sep_x = torch.tensor([pad_token], dtype=torch.long)
    sep_y = torch.tensor([-100], dtype=torch.long)

    def _flush() -> None:
        nonlocal cur_x, cur_y, cur_len
        if cur_len == 0:
            return
        cat_x = torch.cat(cur_x)[:ctx_len]
        cat_y = torch.cat(cur_y)[:ctx_len]
        if cat_x.numel() < ctx_len:
            pad_n = ctx_len - cat_x.numel()
            cat_x = torch.cat([cat_x, torch.full((pad_n,), pad_token, dtype=torch.long)])
            cat_y = torch.cat([cat_y, torch.full((pad_n,), -100, dtype=torch.long)])
        if (cat_y >= 0).any():
            blocks_x.append(cat_x.to(torch.uint16))
            blocks_y.append(cat_y.to(torch.int32))
        cur_x, cur_y, cur_len = [], [], 0

    for ex in examples:
        x_t = ex["x"].reshape(-1).to(torch.long)[:ctx_len]
        y_t = ex["y"].reshape(-1).to(torch.long)[:ctx_len]
        n = x_t.numel()
        if n < 16 or n != y_t.numel() or not (y_t >= 0).any():
            continue
        need = n + (1 if cur_len > 0 else 0)
        if cur_len > 0 and cur_len + need > ctx_len:
            _flush()
        if cur_len > 0:
            cur_x.append(sep_x)
            cur_y.append(sep_y)
            cur_len += 1
        cur_x.append(x_t)
        cur_y.append(y_t)
        cur_len += n
        if cur_len >= ctx_len - 32:
            _flush()
    _flush()

    if not blocks_x:
        if allow_empty:
            return torch.empty((0, ctx_len), dtype=torch.uint16), torch.empty((0, ctx_len), dtype=torch.int32)
        raise RuntimeError("No valid code/FIM sequences available to pack into blocks.")
    return torch.stack(blocks_x, dim=0), torch.stack(blocks_y, dim=0)


def extract_item_xy(
    ex: Any,
    enc: tiktoken.Encoding,
    context_len: int,
    rng: random.Random,
) -> list[dict[str, torch.Tensor]]:
    """Build both standard SFT and FIM span sequences from a cached tokenized conversation."""
    out: list[dict[str, torch.Tensor]] = []
    if isinstance(ex, dict):
        raw_x, raw_y = ex["x"], ex["y"]
    else:
        raw_x, raw_y = ex[0], ex[1]
    x_ids = (raw_x.tolist() if isinstance(raw_x, torch.Tensor) else list(raw_x))[:context_len]
    y_ids = (raw_y.tolist() if isinstance(raw_y, torch.Tensor) else list(raw_y))[:context_len]

    if len(x_ids) >= 32 and len(x_ids) == len(y_ids):
        yt = torch.tensor(y_ids, dtype=torch.long)
        if (yt >= 0).any():
            out.append({"x": torch.tensor(x_ids, dtype=torch.long), "y": yt})

    ans_ids = [t for t in y_ids if t >= 0]
    if len(ans_ids) >= 24:
        ans_text = enc.decode(ans_ids)
        pair = build_fim_example(ans_text, rng)
        if pair is not None:
            fim_prompt, fim_mid = pair
            p_ids = enc.encode(fim_prompt, allowed_special="all")
            m_ids = enc.encode(fim_mid + "<|endoftext|>", allowed_special="all")
            full = (p_ids + m_ids)[:context_len]
            if len(full) >= 32:
                raw_labels = [-100] * len(p_ids) + m_ids
                x_t = torch.tensor(full[:-1], dtype=torch.long)
                y_t = torch.tensor(raw_labels[1 : len(full)], dtype=torch.long)
                if len(y_t) == len(x_t) and (y_t >= 0).any():
                    out.append({"x": x_t, "y": y_t})
    return out


def build_fim_cache(cache_out: Path, context_len: int, max_examples: int = 32000) -> Path:
    """Create dense packed full-context FIM + OpenCodeInstruct block cache."""
    packed_path = cache_out.parent / f"fim_code_packed_{context_len}_v2.pt"
    if packed_path.is_file() and packed_path.stat().st_size > 20_000:
        return packed_path

    enc = tiktoken.get_encoding("gpt2")
    rng = random.Random(42)
    samples: list[dict[str, torch.Tensor]] = []

    src_coder = TRAINING_ROOT / "symon-322m-instruct/sft/data/sft_coder_4k_cache.pt"
    src_inst = TRAINING_ROOT / "symon-322m-instruct/sft/data/sft_instruct_4k_cache.pt"
    sources: list[tuple[Path, int]] = [(src_coder, max_examples), (src_inst, max_examples // 4)]

    for src_p, limit in sources:
        if not src_p.is_file():
            continue
        blob = torch.load(src_p, map_location="cpu", weights_only=False)
        raw_train = list(blob.get("train", []))
        rng.shuffle(raw_train)
        for ex in raw_train[:limit]:
            samples.extend(extract_item_xy(ex, enc, context_len, rng))

    for task in UNIT_TEST_TASKS:
        p_ids = enc.encode(task["prompt"], allowed_special="all")
        m_ids = enc.encode(task["code"] + "<|endoftext|>", allowed_special="all")
        full = (p_ids + m_ids)[:context_len]
        raw_labels = [-100] * len(p_ids) + m_ids
        x_t = torch.tensor(full[:-1], dtype=torch.long)
        y_t = torch.tensor(raw_labels[1 : len(full)], dtype=torch.long)
        if len(y_t) == len(x_t) and (y_t >= 0).any():
            samples.append({"x": x_t, "y": y_t})

    rng.shuffle(samples)
    pack_x, pack_y = pack_examples_to_blocks(samples, context_len, pad_token=enc.eot_token)
    packed_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = packed_path.with_suffix(".pt.tmp")
    torch.save(
        {"x": pack_x, "y": pack_y, "context_len": context_len, "blocks": int(pack_x.size(0)), "raw_examples": len(samples)},
        tmp_p,
    )
    tmp_p.replace(packed_path)
    return packed_path
