#!/usr/bin/env python3
"""
training/symon-14b-coder/run_coder_rung.py
==========================================
Unified 100% first-party, hardware- and curriculum-adaptive runner for the
Symon-Coder progressive ladder:
  symon-coder-a (322M 4K SFT+DPO) -> symon-coder-b (322M FIM + Unit-Test RL) ->
  symon-coder-c (560M Scratch Dense) -> symon-coder-d (1.16B Scratch w/ Host RAM AdamW) ->
  symon-coder-e (2.96B FSDP) -> symon-coder-f (6.93B FSDP) -> symon-14b-coder (14.04B FSDP)

Receptive adaptation rather than a static textbook loop:
  - GPUReceptiveTuner: dynamically fills RTX 5070 Ti VRAM (~68-84% envelope),
    disables wasteful activation recomputation when VRAM allows, compiles
    blocks dynamically (`dynamic=True`) for zero-repack batch scaling (`micro_batch`),
    adapts gradient accumulation to keep optimizer step size stable, and recovers
    cleanly from OOM or thermal pressure.
  - AdaptiveCurriculumScheduler: packs full-context FIM + OpenCodeInstruct blocks
    (zero 1x62 token starvation), tracks stream EMA losses & loss velocity across
    pretrain / packed code+FIM / val, drives plasticity-aware WSD+cosine LR, and runs
    KV-cached GRPO unit-test RL across 20 deterministic challenges with self-taught
    passing solution replay.

Zero third-party base weights; every trained artifact emits native SymonForCausalLM / `symon` GGUF
under SymonSaysLLC Proprietary License 1.0.
"""

from __future__ import annotations

import os

# Configure allocator & Triton fusion BEFORE importing torch.
os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import json
import math
import mmap
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import tiktoken
import torch
import torch.nn as nn
import torch.nn.functional as F

RUNG_DIR = Path(__file__).resolve().parent
TRAINING_ROOT = RUNG_DIR.parent
REPO_ROOT = TRAINING_ROOT.parent
ENGINE_TORCH = TRAINING_ROOT / "engines" / "transformer_torch"
LADDER_PATH = RUNG_DIR / "ladder.json"

for p in (str(ENGINE_TORCH), str(TRAINING_ROOT / "symon-322m-instruct" / "sft")):
    if p not in sys.path:
        sys.path.insert(0, p)

from config_322m import ModelConfig  # noqa: E402
from provenance import enforce_first_party_provenance, write_provenance_artifacts  # noqa: E402
from transformer_322m import ModernTransformerLM  # noqa: E402

FIM_PREFIX = "<|fim_prefix|>"
FIM_SUFFIX = "<|fim_suffix|>"
FIM_MIDDLE = "<|fim_middle|>"
CODE_SEP = "\n<|endoftext|>\n"


# Built-in self-contained Python & FIM verification suite (20 deterministic tasks, 100% first-party)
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


def _meta_param_count(mcfg: ModelConfig) -> int:
    with torch.device("meta"):
        m = ModernTransformerLM(mcfg)
        return sum(p.numel() for p in m.parameters())


def _pack_examples_to_blocks(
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


def _extract_item_xy(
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


def _build_fim_cache(cache_out: Path, context_len: int, max_examples: int = 32000) -> Path:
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
            samples.extend(_extract_item_xy(ex, enc, context_len, rng))

    # Include all 20 deterministic unit-test & FIM tasks cleanly in the packed pool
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
    pack_x, pack_y = _pack_examples_to_blocks(samples, context_len, pad_token=enc.eot_token)
    packed_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = packed_path.with_suffix(".pt.tmp")
    torch.save(
        {"x": pack_x, "y": pack_y, "context_len": context_len, "blocks": int(pack_x.size(0)), "raw_examples": len(samples)},
        tmp_p,
    )
    tmp_p.replace(packed_path)
    return packed_path


class CPUOffloadedAdamW:
    """
    High-throughput pinned host-RAM AdamW:
      - Keeps BF16 weights & gradients on GPU for Tensor-Core compute
      - Stages FP32 master weights, AdamW m/v moments, and a shared page-locked BF16 DMA buffer in DDR4 RAM
      - Cuts PCIe DMA traffic 2x (BF16 over the wire) with async non-blocking copies and zero per-step mallocs
    """

    def __init__(self, params: list[nn.Parameter], *, lr: float = 1e-4, weight_decay: float = 0.1) -> None:
        self.gpu_params = [p for p in params if p.requires_grad]
        self.has_cuda = any(p.device.type == "cuda" for p in self.gpu_params)
        if self.has_cuda:
            cpu_count = os.cpu_count() or 8
            # Use physical performance cores (avoid SMT contention during AVX2 FP32 vector updates)
            torch.set_num_threads(max(4, min(10, max(1, cpu_count // 2) if cpu_count >= 12 else cpu_count)))

        self.master_params: list[nn.Parameter] = []
        self.cpu_grad_fp32: list[torch.Tensor] = []
        self.cpu_io_buf: list[torch.Tensor] = []
        decay_master: list[nn.Parameter] = []
        nodecay_master: list[nn.Parameter] = []

        for p in self.gpu_params:
            # Keep master/m/v in normal THP-backed DDR4; reserve locked pin_memory solely for shared DMA IO
            mp_t = p.detach().to(device="cpu", dtype=torch.float32)
            mp = nn.Parameter(mp_t, requires_grad=True)
            fp32_g = torch.zeros_like(mp_t, device="cpu")
            mp.grad = fp32_g
            self.master_params.append(mp)
            self.cpu_grad_fp32.append(fp32_g)
            self.cpu_io_buf.append(
                torch.empty(p.shape, device="cpu", dtype=p.dtype, pin_memory=self.has_cuda)
            )
            if p.dim() >= 2:
                decay_master.append(mp)
            else:
                nodecay_master.append(mp)

        param_groups: list[dict[str, Any]] = []
        if decay_master:
            param_groups.append({"params": decay_master, "weight_decay": weight_decay})
        if nodecay_master:
            param_groups.append({"params": nodecay_master, "weight_decay": 0.0})
        self.opt = torch.optim.AdamW(param_groups, lr=lr, betas=(0.9, 0.95))

    def zero_grad(self) -> None:
        for p in self.gpu_params:
            p.grad = None

    @property
    def param_groups(self) -> list[dict[str, Any]]:
        return self.opt.param_groups

    def state_dict(self) -> dict[str, Any]:
        return self.opt.state_dict()

    def load_state_dict(self, sd: dict[str, Any]) -> None:
        self.opt.load_state_dict(sd)

    @torch.no_grad()
    def step(self) -> float:
        active_idxs: list[int] = []
        dev: torch.device | None = None
        for idx, (gp, io_buf) in enumerate(zip(self.gpu_params, self.cpu_io_buf)):
            if gp.grad is not None:
                if dev is None and gp.device.type == "cuda":
                    dev = gp.device
                io_buf.copy_(gp.grad.detach(), non_blocking=self.has_cuda)
                active_idxs.append(idx)
        if dev is not None:
            torch.cuda.synchronize(dev)

        for idx in active_idxs:
            self.cpu_grad_fp32[idx].copy_(self.cpu_io_buf[idx])

        gnorm = float(torch.nn.utils.clip_grad_norm_(self.master_params, 1.0).item())
        self.opt.step()

        for gp, mp, io_buf in zip(self.gpu_params, self.master_params, self.cpu_io_buf):
            io_buf.copy_(mp.data)
            gp.data.copy_(io_buf, non_blocking=self.has_cuda)
        if dev is not None:
            torch.cuda.synchronize(dev)
        return gnorm


class GPUReceptiveTuner:
    """
    Dynamically tunes micro_batch, grad_accum, and activation checkpointing against
    actual measured VRAM headroom, throughput (tok/s), and GPU temperature — eliminating
    idle VRAM while automatically backing off before OOM or thermal throttling.
    """

    def __init__(
        self,
        *,
        device: torch.device,
        initial_mb: int,
        initial_accum: int,
        ctx_len: int,
        offload_cpu: bool,
        model: ModernTransformerLM,
        max_mb: int = 10,
        target_vram_lo: float = 0.74,
        target_vram_hi: float = 0.95,
        thermal_throttle_c: int = 84,
    ) -> None:
        self.device = device
        self.mb = max(1, initial_mb)
        self.accum = max(1, initial_accum)
        self.target_seqs = max(1, self.mb * self.accum)
        self.ctx_len = ctx_len
        self.offload_cpu = offload_cpu
        self.model = model
        self.max_mb = max_mb
        self.target_vram_lo = target_vram_lo
        self.target_vram_hi = target_vram_hi
        self.thermal_throttle_c = thermal_throttle_c
        self.oom_ceiling_mb: int | None = None
        self.tps_by_mb: dict[int, float] = {}
        self.total_vram_gb = (
            torch.cuda.get_device_properties(device).total_memory / (1024**3)
            if device.type == "cuda" and torch.cuda.is_available()
            else 0.0
        )
        self._last_gpu_poll_step = -999
        self._cached_temp_c = 65
        self._cached_power_w = 0.0

    def query_thermals(self, step: int) -> tuple[int, float]:
        if self.device.type != "cuda":
            return 0, 0.0
        if step - self._last_gpu_poll_step >= 8:
            self._last_gpu_poll_step = step
            try:
                out = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                    text=True,
                    timeout=1.0,
                ).strip()
                parts = [p.strip() for p in out.splitlines()[0].split(",")]
                self._cached_temp_c = int(float(parts[0]))
                self._cached_power_w = float(parts[1])
            except Exception:
                pass
        return self._cached_temp_c, self._cached_power_w

    def sync_accum(self) -> None:
        self.accum = max(1, round(self.target_seqs / max(1, self.mb)))

    def handle_oom(self) -> bool:
        """Recover from CUDA OOM by lowering micro_batch (or enabling grad_ckpt) without crashing."""
        if self.device.type == "cuda":
            torch.cuda.empty_cache()
        self.oom_ceiling_mb = max(1, self.mb)
        if self.mb > 1:
            self.mb -= 1
            self.sync_accum()
            print(
                f"[ADAPTIVE-GPU] OOM caught -> stepped down micro_batch={self.mb}, accum={self.accum}",
                flush=True,
            )
            return True
        if not self.model.cfg.use_grad_checkpoint:
            self.model.cfg.use_grad_checkpoint = True
            print("[ADAPTIVE-GPU] OOM at mb=1 -> re-enabled use_grad_checkpoint=True", flush=True)
            return True
        return False

    def adapt(self, step: int, tok_per_sec: float) -> None:
        if self.device.type != "cuda" or self.total_vram_gb <= 0:
            return
        temp_c, _power_w = self.query_thermals(step)
        alloc_gb = torch.cuda.max_memory_allocated(self.device) / (1024**3)
        reserved_gb = torch.cuda.max_memory_reserved(self.device) / (1024**3)
        ratio = alloc_gb / self.total_vram_gb
        prev_best = self.tps_by_mb.get(self.mb, 0.0)
        self.tps_by_mb[self.mb] = max(prev_best, tok_per_sec) if prev_best == 0 else (0.7 * prev_best + 0.3 * tok_per_sec)

        # Back off gently only on genuine allocated VRAM pressure or high thermal limit
        if ratio > self.target_vram_hi or temp_c >= self.thermal_throttle_c:
            if self.mb > 1:
                self.mb -= 1
                self.sync_accum()
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats(self.device)
                print(
                    f"[ADAPTIVE-GPU] step {step} | pressure/thermal (alloc {alloc_gb:.2f} / res {reserved_gb:.2f} / {self.total_vram_gb:.1f} GB={ratio*100:.0f}%, {temp_c}C) "
                    f"-> micro_batch={self.mb}, accum={self.accum}",
                    flush=True,
                )
            elif not self.model.cfg.use_grad_checkpoint and ratio > self.target_vram_hi:
                self.model.cfg.use_grad_checkpoint = True
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats(self.device)
                print(f"[ADAPTIVE-GPU] step {step} | enabling grad_ckpt=True (alloc {alloc_gb:.2f} GB)", flush=True)
            return

        # Step up into hungry VRAM headroom while GPU has compute & thermal margin
        if ratio < self.target_vram_lo and temp_c <= (self.thermal_throttle_c - 4):
            next_mb = self.mb + 1
            if next_mb <= self.max_mb and (self.oom_ceiling_mb is None or next_mb < self.oom_ceiling_mb):
                # Only promote if we haven't already measured lower tok/s at next_mb
                if next_mb not in self.tps_by_mb or self.tps_by_mb[next_mb] >= self.tps_by_mb[self.mb] * 0.97:
                    self.mb = next_mb
                    self.sync_accum()
                    torch.cuda.reset_peak_memory_stats(self.device)
                    print(
                        f"[ADAPTIVE-GPU] step {step} | headroom receptive (alloc {alloc_gb:.2f}/{self.total_vram_gb:.1f} GB={ratio*100:.0f}%, "
                        f"{tok_per_sec:,.0f} tok/s, {temp_c}C) -> scaling micro_batch={self.mb}, accum={self.accum}",
                        flush=True,
                    )

    def state_dict(self) -> dict[str, Any]:
        return {
            "mb": self.mb,
            "accum": self.accum,
            "oom_ceiling_mb": self.oom_ceiling_mb,
            "use_grad_checkpoint": bool(self.model.cfg.use_grad_checkpoint),
        }


class AdaptiveCurriculumScheduler:
    """
    Receptive data & optimization scheduler:
      - Warmup + WSD/Cosine LR modulated by gradient stability and loss velocity
      - Balances pretrain vs packed Code+FIM dynamically by real stream receptiveness
      - Ramps KV-cached unit-test GRPO RL frequency cleanly as code coherence emerges
    """

    def __init__(self, *, base_lr: float, total_steps: int, base_seqs: int) -> None:
        self.base_lr = float(base_lr)
        self.total_steps = max(1, int(total_steps))
        self.base_seqs = max(1, int(base_seqs))
        self.warmup_steps = max(40, min(400, int(0.03 * self.total_steps)))
        self.decay_steps = max(200, int(0.15 * self.total_steps))
        self.ema_pretrain: float | None = None
        self.ema_code: float | None = None
        self.ema_gnorm: float = 0.6
        self.last_window_loss: float | None = None
        self.plateau_windows = 0
        self.code_ratio = 0.70
        self.rl_every = 15
        self.rl_nonzero_hits = 0
        self.rl_passes = 0
        self.self_taught_pool: list[dict[str, torch.Tensor]] = []
        self.hard_code_pool: list[int] = []
        self.task_pass_ema: dict[str, float] = {}

    def update(self, stream: str, loss: float, gnorm: float) -> None:
        if stream == "pretrain":
            self.ema_pretrain = loss if self.ema_pretrain is None else (0.9 * self.ema_pretrain + 0.1 * loss)
        else:
            self.ema_code = loss if self.ema_code is None else (0.9 * self.ema_code + 0.1 * loss)
        self.ema_gnorm = 0.9 * self.ema_gnorm + 0.1 * min(gnorm, 5.0)

    def step_adaptation(self, step: int, active_loss: float) -> None:
        if step % 25 != 0:
            return
        cur = self.ema_pretrain if self.ema_pretrain is not None else active_loss
        if self.last_window_loss is not None:
            delta = self.last_window_loss - cur
            if delta < 0.008:
                self.plateau_windows += 1
            else:
                self.plateau_windows = max(0, self.plateau_windows - 1)
        self.last_window_loss = cur

        # Pure-coder priority: devote 65%->90% of optimizer budget to dense 4K Code+FIM
        base_code = 0.65 if (self.ema_pretrain or 4.5) > 4.2 else 0.78
        if (self.ema_pretrain or 4.5) < 3.4 or (self.ema_code or 9.0) < 3.2:
            base_code = 0.85
        if self.plateau_windows >= 2:
            base_code = min(0.90, base_code + 0.05)
        self.code_ratio = base_code

        # Ramp RL cadence aggressively so hard failing problems get continuous pressure
        if (self.ema_code or 9.0) < 2.2 or self.rl_nonzero_hits >= 2:
            self.rl_every = 6
        elif (self.ema_code or 9.0) < 3.2 or self.rl_nonzero_hits >= 1:
            self.rl_every = 10
        else:
            self.rl_every = 20

    def pick_rl_task(self, tasks: list[dict[str, str]]) -> dict[str, str]:
        """Bias RL rollouts heavily toward unsolved/failing challenges instead of easy A-grade ones."""
        weights = []
        for t in tasks:
            p = self.task_pass_ema.get(t["id"], 0.0)
            # Solved tasks (p~1.0) drop to 0.25 weight; failing tasks stay at 1.0-1.25
            weights.append(max(0.20, 1.25 - p))
        return random.choices(tasks, weights=weights, k=1)[0]

    def record_task_outcome(self, task_id: str, mean_reward: float) -> None:
        pass_signal = 1.0 if mean_reward >= 0.5 else 0.0
        prev = self.task_pass_ema.get(task_id, 0.25)
        self.task_pass_ema[task_id] = 0.7 * prev + 0.3 * pass_signal

    def update_hard_blocks(self, block_ids: list[int], batch_loss: float) -> None:
        if not block_ids:
            return
        ref = self.ema_code if self.ema_code is not None else 2.8
        if batch_loss > ref * 1.12:
            existing = set(self.hard_code_pool)
            for idx in block_ids:
                if idx >= 0 and idx not in existing:
                    self.hard_code_pool.append(idx)
                    existing.add(idx)
            if len(self.hard_code_pool) > 512:
                del self.hard_code_pool[: len(self.hard_code_pool) - 512]
        elif batch_loss < ref * 0.82 and self.hard_code_pool:
            drop = set(block_ids)
            self.hard_code_pool = [idx for idx in self.hard_code_pool if idx not in drop]

    def choose_stream(self, has_pretrain: bool, step: int, accum_idx: int) -> str:
        if not has_pretrain:
            return "code_fim"
        # Interleave code_fim micro-batches proportionally inside EVERY optimizer step so steps stay smooth
        threshold = max(1, int(round(self.code_ratio * 10)))
        slot = (step * 7 + accum_idx * 3) % 10
        return "code_fim" if slot < threshold else "pretrain"

    def compute_lr(self, step: int, start_step: int, current_seqs: int, last_gnorm: float) -> float:
        # Smooth warmup (and gentle post-resume ramp across first 40 resumed steps)
        steps_since = step - start_step
        if step <= self.warmup_steps:
            sched = self.base_lr * (step / max(1, self.warmup_steps))
        elif steps_since <= 30:
            sched = self.base_lr * (0.4 + 0.6 * (steps_since / 30.0))
        elif step >= self.total_steps - self.decay_steps:
            progress = min(1.0, max(0.0, (step - (self.total_steps - self.decay_steps)) / max(1, self.decay_steps)))
            min_lr = self.base_lr * 0.12
            sched = min_lr + 0.5 * (self.base_lr - min_lr) * (1.0 + math.cos(math.pi * progress))
        else:
            sched = self.base_lr

        # Mild sqrt batch scaling (capped safely) when GPU tuner increases batch occupancy
        batch_scale = min(1.25, math.sqrt(max(1.0, current_seqs / float(self.base_seqs))))
        # Plasticity modulation: damp on grad spikes, mild boost on calm plateau
        plasticity = 1.0
        if last_gnorm > max(1.8, 2.5 * self.ema_gnorm):
            plasticity = 0.78
        elif self.plateau_windows >= 2 and last_gnorm < 0.75:
            plasticity = 1.10
        return sched * batch_scale * plasticity

    def state_dict(self) -> dict[str, Any]:
        return {
            "ema_pretrain": self.ema_pretrain,
            "ema_code": self.ema_code,
            "ema_gnorm": self.ema_gnorm,
            "code_ratio": self.code_ratio,
            "rl_every": self.rl_every,
            "rl_passes": self.rl_passes,
        }


@torch.no_grad()
def _kv_generate_completion(
    model: ModernTransformerLM,
    prompt_t: torch.Tensor,
    *,
    ctx_limit: int,
    max_gen_tokens: int,
    temp: float,
    eos_id: int = 50256,
) -> torch.Tensor:
    """Fast O(1)-per-token KV-cached rollout reusing ModernTransformerLM's cache."""
    raw_model = model
    kv_caches: list[Any] = [None] * raw_model.cfg.n_layers
    device = prompt_t.device
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
        logits, _, kv_caches = raw_model(prompt_t, targets=None, kv_caches=kv_caches, start_pos=0)

    tokens = [prompt_t[0]]
    cur_pos = int(prompt_t.size(1))
    for _ in range(max_gen_tokens):
        if cur_pos >= ctx_limit:
            break
        next_logits = logits[:, -1, :] / max(temp, 1e-5)
        probs = F.softmax(next_logits.float(), dim=-1)
        nxt = torch.multinomial(probs, num_samples=1)
        tokens.append(nxt.view(-1))
        if int(nxt.item()) == eos_id:
            break
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
            logits, _, kv_caches = raw_model(nxt, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
        cur_pos += 1
    return torch.cat(tokens, dim=0)


def _run_rl_step(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    device: torch.device,
    *,
    ctx_limit: int,
    max_gen_tokens: int = 128,
    self_taught_pool: list[dict[str, torch.Tensor]] | None = None,
    curriculum: AdaptiveCurriculumScheduler | None = None,
    loss_weight: float = 0.25,
) -> tuple[torch.Tensor, float, bool]:
    """Sample 4 KV-cached completions per hard challenge and stream GRPO gradients 1 rollout at a time."""
    if device.type == "cuda":
        torch.cuda.empty_cache()
    task = curriculum.pick_rl_task(UNIT_TEST_TASKS) if curriculum is not None else random.choice(UNIT_TEST_TASKS)
    prompt_ids = enc.encode(task["prompt"], allowed_special="all")
    prompt_t = torch.tensor([prompt_ids], dtype=torch.long, device=device)

    completions: list[torch.Tensor] = []
    rewards: list[float] = []
    model.eval()
    for temp in (0.2, 0.5, 0.8, 1.0):
        seq = _kv_generate_completion(
            model,
            prompt_t,
            ctx_limit=ctx_limit,
            max_gen_tokens=max_gen_tokens,
            temp=temp,
            eos_id=enc.eot_token,
        )
        gen_ids = seq[len(prompt_ids) :].tolist()
        text = enc.decode(gen_ids)
        r = evaluate_python_verifier(text, task["tests"])
        completions.append(seq)
        rewards.append(r)
        if r >= 1.0 and self_taught_pool is not None and seq.numel() >= 20:
            y_lbl = seq[1:].clone().cpu()
            y_lbl[: max(0, len(prompt_ids) - 1)] = -100
            x_seq = seq[:-1].cpu()
            if (y_lbl >= 0).any():
                self_taught_pool.append({"x": x_seq, "y": y_lbl})
                if len(self_taught_pool) > 512:
                    self_taught_pool.pop(0)

    model.train()
    mean_r = float(sum(rewards) / max(1, len(rewards)))
    if curriculum is not None:
        curriculum.record_task_outcome(task["id"], mean_r)
    r_t = torch.tensor(rewards, dtype=torch.float32, device=device)
    has_signal = float(r_t.std().item()) >= 1e-6
    if not has_signal:
        return torch.zeros((), device=device), mean_r, False
    adv = (r_t - r_t.mean()) / (r_t.std() + 1e-6)
    valid_items: list[tuple[torch.Tensor, torch.Tensor, torch.Tensor]] = []
    max_seq_t = 0
    for seq, a in zip(completions, adv):
        if seq.numel() <= len(prompt_ids) + 1:
            continue
        raw_x = seq[:-1][:ctx_limit]
        raw_y = seq[1 : 1 + raw_x.numel()].clone()
        raw_y[: max(0, len(prompt_ids) - 1)] = -100
        if (raw_y >= 0).any():
            valid_items.append((raw_x, raw_y, a))
            max_seq_t = max(max_seq_t, int(raw_x.numel()))
    if not valid_items:
        return torch.zeros((), device=device), mean_r, False

    bucket_t = min(ctx_limit, max(256, ((max_seq_t + 255) // 256) * 256))
    n_valid = len(valid_items)
    applied = False
    if device.type == "cuda":
        torch.cuda.empty_cache()
    for raw_x, raw_y, a in valid_items:
        pad_n = bucket_t - int(raw_x.numel())
        if pad_n > 0:
            x = torch.cat([raw_x, torch.full((pad_n,), enc.eot_token, dtype=torch.long, device=device)]).unsqueeze(0)
            y = torch.cat([raw_y, torch.full((pad_n,), -100, dtype=torch.long, device=device)])
        else:
            x = raw_x.unsqueeze(0)
            y = raw_y
        try:
            with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
                logits, _, _ = model(x)
            valid_mask = y >= 0
            # Slice only completion positions before casting to float32 to save ~4x VRAM
            logits_v = logits[0][valid_mask].float()
            y_v = y[valid_mask]
            del logits
            logp_v = F.log_softmax(logits_v, dim=-1)
            tok_lp = logp_v.gather(-1, y_v.unsqueeze(-1)).squeeze(-1).mean()
            loss_i = -(a / float(n_valid)) * float(loss_weight) * tok_lp
            loss_i.backward()
            del logits_v, logp_v, tok_lp, loss_i
            applied = True
        except torch.cuda.OutOfMemoryError:
            if device.type == "cuda":
                torch.cuda.empty_cache()
            print("[WARN] RL backward rollout hit CUDA VRAM limit; skipped rollout cleanly.", flush=True)
            break
    return torch.zeros((), device=device), mean_r, applied


def _sample_memmap_batch(
    mm: np.memmap,
    ctx_len: int,
    micro_batch: int,
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Slice contiguous full-context pretrain sequences from persistent memmap cleanly."""
    hi = len(mm) - ctx_len - 2
    starts = np.random.randint(0, hi, size=micro_batch)
    x_np = np.stack([mm[s : s + ctx_len].astype(np.int64) for s in starts])
    y_np = np.stack([mm[s + 1 : s + 1 + ctx_len].astype(np.int64) for s in starts])
    x_t = torch.from_numpy(x_np)
    y_t = torch.from_numpy(y_np)
    if device.type == "cuda":
        return x_t.pin_memory().to(device, non_blocking=True), y_t.pin_memory().to(device, non_blocking=True)
    return x_t.to(device), y_t.to(device)


def _sample_packed_code_batch(
    pack_x: torch.Tensor,
    pack_y: torch.Tensor,
    micro_batch: int,
    device: torch.device,
    *,
    hard_pool: list[int] | None = None,
) -> tuple[torch.Tensor, torch.Tensor, list[int]]:
    """Sample full-context packed Code+FIM blocks with ~35% online hard-example replay."""
    n_blocks = int(pack_x.size(0))
    n_hard = min(max(1, micro_batch // 3), len(hard_pool)) if (hard_pool and len(hard_pool) >= 4) else 0
    if n_hard > 0 and hard_pool is not None:
        hard_picks = torch.tensor(random.sample(hard_pool, n_hard), dtype=torch.long)
        uni_picks = torch.randint(0, n_blocks, (micro_batch - n_hard,))
        idx = torch.cat([hard_picks, uni_picks], dim=0)
    else:
        idx = torch.randint(0, n_blocks, (micro_batch,))
    x_t = pack_x[idx].to(torch.long)
    y_t = pack_y[idx].to(torch.long)
    idx_list = [int(i) for i in idx.tolist()]
    if device.type == "cuda":
        return x_t.pin_memory().to(device, non_blocking=True), y_t.pin_memory().to(device, non_blocking=True), idx_list
    return x_t.to(device), y_t.to(device), idx_list


@torch.no_grad()
def _evaluate_val_loss(
    model: ModernTransformerLM,
    val_mm: np.memmap | None,
    ctx_len: int,
    device: torch.device,
    *,
    batches: int = 4,
) -> float | None:
    if val_mm is None or len(val_mm) <= ctx_len + 4:
        return None
    model.eval()
    losses: list[float] = []
    step_stride = max(1, (len(val_mm) - ctx_len - 2) // batches)
    for bi in range(batches):
        s = (bi * step_stride) % max(1, len(val_mm) - ctx_len - 2)
        xb = torch.from_numpy(val_mm[s : s + ctx_len].astype(np.int64)).unsqueeze(0).to(device)
        yb = torch.from_numpy(val_mm[s + 1 : s + 1 + ctx_len].astype(np.int64)).unsqueeze(0).to(device)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
            _, loss, _ = model(xb, yb, ce_chunk_size=1024)
        if loss is not None:
            losses.append(float(loss.item()))
    model.train()
    return (sum(losses) / len(losses)) if losses else None


def _save_rung_checkpoint(
    *,
    ckpt_dir: Path,
    model: ModernTransformerLM,
    optimizer: Any,
    mcfg: ModelConfig,
    spec: dict[str, Any],
    step: int,
    best_loss: float,
    tuner: GPUReceptiveTuner,
    curriculum: AdaptiveCurriculumScheduler,
    val_loss: float | None = None,
) -> None:
    """Publish atomic checkpoint (preserving .pt.prev) with full optimizer + RNG + adaptive state."""
    latest_pt = ckpt_dir / "latest.pt"
    prev_pt = ckpt_dir / "latest.pt.prev"
    raw_model = model.module if hasattr(model, "module") else model
    rng_state = {
        "torch": torch.get_rng_state(),
        "numpy": np.random.get_state(),
        "torch_cuda": torch.cuda.get_rng_state() if torch.cuda.is_available() else None,
    }
    payload = {
        "step": step,
        "best_val_loss": float(best_loss),
        "last_val_loss": float(val_loss) if val_loss is not None else None,
        "model_config": mcfg.to_dict(),
        "model_state_dict": raw_model.clean_state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "rng_state": rng_state,
        "adaptive_state": {"tuner": tuner.state_dict(), "curriculum": curriculum.state_dict()},
    }
    tmp_p = ckpt_dir / ".latest.tmp"
    torch.save(payload, tmp_p)
    if latest_pt.is_file():
        try:
            latest_pt.replace(prev_pt)
        except OSError:
            pass
    tmp_p.replace(latest_pt)

    is_best = (float(val_loss) <= float(best_loss)) if val_loss is not None else (not (ckpt_dir / "best.pt").is_file())
    if is_best:
        best_payload = {k: v for k, v in payload.items() if k != "optimizer_state_dict"}
        tmp_b = ckpt_dir / ".best.tmp"
        torch.save(best_payload, tmp_b)
        tmp_b.replace(ckpt_dir / "best.pt")

    summary = {
        "rung": spec["id"],
        "model_name": spec["name"],
        "final_step": step,
        "best_val_loss": round(float(best_loss), 4),
        "adaptive_tuner": tuner.state_dict(),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    (ckpt_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Symon-Coder Adaptive Ladder Runner (Rungs A..G -> symon-14b-coder)")
    parser.add_argument("--rung", required=True, help="Rung ID from training/symon-14b-coder/ladder.json")
    parser.add_argument("--mode", choices=("check", "prepare", "train", "fim-rl", "eval", "export"), default="check")
    parser.add_argument("--steps", type=int, default=0, help="Override training steps (0 = rung default)")
    parser.add_argument("--save-every", type=int, default=200)
    parser.add_argument("--lr", type=float, default=2.2e-4)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--no-compile", action="store_true", help="Disable per-block dynamic torch.compile")
    parser.add_argument("--no-adapt", action="store_true", help="Disable dynamic micro-batch VRAM scaling")
    args = parser.parse_args()

    spec = get_rung_spec(args.rung)
    mcfg = ModelConfig.from_dict(spec["model_config"])
    plan = spec["train_plan"]
    rung_root = RUNG_DIR / "rungs" / args.rung
    data_dir = rung_root / "data"
    ckpt_dir = rung_root / "checkpoints"
    runs_dir = rung_root / "runs"
    exp_dir = rung_root / "exports"
    for d in (data_dir, ckpt_dir, runs_dir, exp_dir):
        d.mkdir(parents=True, exist_ok=True)

    exact_params = _meta_param_count(mcfg)
    print("============================================================================")
    print(f"SYMON-CODER LADDER | Rung {spec['rung']} ({spec['id']}) | mode={args.mode}")
    print(f"Architecture  : {exact_params:,} params ({exact_params/1e9:.2f}B) | L={mcfg.n_layers} d={mcfg.d_model} ctx={mcfg.context_len}")
    print(f"Hardware Tier : {spec['hardware_tier']}")
    print("Ownership     : SymonSaysLLC Proprietary License 1.0 | external_base_weights=False")
    print("============================================================================")

    if args.mode == "check":
        sample_fim = build_fim_example("def add(a, b):\n    total = a + b\n    return total\n", random.Random(7))
        assert sample_fim is not None and FIM_PREFIX in sample_fim[0] and FIM_MIDDLE in sample_fim[0]
        pass_r = evaluate_python_verifier(UNIT_TEST_TASKS[0]["code"], UNIT_TEST_TASKS[0]["tests"])
        fail_r = evaluate_python_verifier("def sum_even(nums): return -999\n", UNIT_TEST_TASKS[0]["tests"])
        assert pass_r == 1.0 and fail_r < 0.0, (pass_r, fail_r)

        # Verify sequence packing & KV-cached RL helper on tiny model
        dev = torch.device("cuda" if (args.device == "auto" and torch.cuda.is_available()) else "cpu")
        tiny = ModelConfig(vocab_size=2048, context_len=64, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=384, use_grad_checkpoint=False)
        tm = ModernTransformerLM(tiny).to(dev, dtype=torch.bfloat16 if dev.type == "cuda" else torch.float32)
        if dev.type == "cuda" and not args.no_compile:
            for i in range(len(tm.blocks)):
                tm.blocks[i] = torch.compile(tm.blocks[i], dynamic=True)
        x = torch.randint(0, tiny.vocab_size, (2, 32), device=dev)
        y = torch.roll(x, shifts=-1, dims=1)
        _, loss, _ = tm(x, y, ce_chunk_size=16)
        assert loss is not None and torch.isfinite(loss)
        loss.backward()
        seq = _kv_generate_completion(tm, x[:1, :8], ctx_limit=64, max_gen_tokens=6, temp=0.7)
        assert seq.numel() >= 8
        px, py = _pack_examples_to_blocks([{"x": x[0].cpu(), "y": y[0].cpu()}, {"x": x[1].cpu(), "y": y[1].cpu()}], 64)
        assert px.shape[1] == 64 and py.shape[1] == 64
        print(f"[PASS] check OK: meta_params={exact_params:,}, tasks={len(UNIT_TEST_TASKS)}, fim=OK, kv_rl=OK, pack=OK, device={dev.type}")
        return 0

    if args.mode == "prepare":
        fim_cache = _build_fim_cache(data_dir / "fim_code_cache.pt", mcfg.context_len)
        pretrain_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/train.bin"
        meta = {
            "rung": spec["id"],
            "exact_params": exact_params,
            "fim_cache": str(fim_cache),
            "pretrain_bin": str(pretrain_bin) if pretrain_bin.is_file() else None,
            "init_from": spec.get("init_from"),
            "prepared_utc": datetime.now(timezone.utc).isoformat(),
        }
        (data_dir / "rung_manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"[PASS] prepared {spec['id']} -> {fim_cache}")
        return 0

    if args.mode == "eval":
        scores = [evaluate_python_verifier(t["code"], t["tests"]) for t in UNIT_TEST_TASKS]
        report = {
            "rung": spec["id"],
            "unit_test_tasks": len(scores),
            "reference_pass_rate": sum(s == 1.0 for s in scores) / len(scores),
        }
        (runs_dir / "eval_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"[PASS] eval verifier suite: {report}")
        return 0

    if args.mode == "export":
        ckpt = args.checkpoint or (ckpt_dir / "best.pt")
        if not ckpt.is_file():
            print(f"[FAIL] No checkpoint found at {ckpt}", file=sys.stderr)
            return 2
        cmd = [
            sys.executable,
            str(ENGINE_TORCH / "export_hf_and_gguf.py"),
            "--checkpoint",
            str(ckpt),
            "--out-dir",
            str(exp_dir / f"{spec['id'].replace('-', '_')}_symon"),
            "--model-name",
            f"Symon-{spec['rung']}-{spec['target_params_label']}",
        ]
        llama_dir = REPO_ROOT / "engine/cpp/src/llama.cpp"
        if llama_dir.is_dir():
            cmd.extend(["--llama-cpp-dir", str(llama_dir)])
        return subprocess.run(cmd).returncode

    # --- Training / Adaptive FIM-RL Modes ---
    world_size = int(os.environ.get("WORLD_SIZE", "1"))
    use_fsdp = bool(plan.get("distributed"))
    if use_fsdp and world_size < 2:
        mem_total_kb = int(
            next((ln.split()[1] for ln in Path("/proc/meminfo").read_text().splitlines() if ln.startswith("MemTotal:")), "0")
        )
        # Single-GPU + 94 GiB host DDR4 offload commissioning mode for up to 3.2B parameters (e.g. symon-coder-e)
        if exact_params <= 3_200_000_000 and mem_total_kb >= 72 * 1024 * 1024 and torch.cuda.is_available():
            use_fsdp = False
            mcfg.use_grad_checkpoint = True
            mcfg.context_len = min(mcfg.context_len, 4096)
            plan = {
                **plan,
                "distributed": False,
                "optimizer_offload": "cpu",
                "micro_batch": 1,
                "grad_accum": max(32, int(plan.get("grad_accum", 32))),
            }
            print(
                f"[SINGLE-BOX MAX-SPEC] Enabling 94 GiB Host-RAM CPUOffloadedAdamW for {spec['id']} "
                f"({exact_params:,} params, ctx={mcfg.context_len}, grad_ckpt=True, mb=1, accum={plan['grad_accum']}).",
                flush=True,
            )
        else:
            bf16_gb = exact_params * 2 / (1024**3)
            print(
                f"[HARDWARE GATE] {spec['id']} ({exact_params:,} params, {bf16_gb:.2f} GiB BF16 weights alone) "
                f"requires multi-GPU FSDP ({spec['hardware_tier']}).\n"
                f"Launch cleanly on cluster via:\n"
                f"  torchrun --nnodes=<N> --nproc_per_node=8 {__file__} --rung {spec['id']} --mode train",
                file=sys.stderr,
            )
            return 2

    if use_fsdp and world_size >= 2:
        import torch.distributed as dist
        from torch.distributed.fsdp import FullyShardedDataParallel as FSDP

        if not dist.is_initialized():
            dist.init_process_group("nccl")
        local_rank = int(os.environ.get("LOCAL_RANK", "0"))
        torch.cuda.set_device(local_rank)
        device = torch.device("cuda", local_rank)
    else:
        device = torch.device("cuda" if (args.device != "cpu" and torch.cuda.is_available()) else "cpu")

    torch.set_float32_matmul_precision("high")
    torch.backends.cuda.matmul.allow_tf32 = True

    offload = plan.get("optimizer_offload") == "cpu"
    # On <900M single-GPU models, bypass redundant activation recompute when VRAM headroom is wide
    if device.type == "cuda" and not offload and not use_fsdp and exact_params < 900_000_000:
        mcfg.use_grad_checkpoint = False

    fim_packed_path = _build_fim_cache(data_dir / "fim_code_cache.pt", mcfg.context_len)
    packed_blob = torch.load(fim_packed_path, map_location="cpu", weights_only=False)
    pack_x: torch.Tensor = packed_blob["x"]
    pack_y: torch.Tensor = packed_blob["y"]

    pretrain_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/train.bin"
    val_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/val.bin"
    train_mm = np.memmap(pretrain_bin, dtype=np.uint16, mode="r") if pretrain_bin.is_file() else None
    val_mm = np.memmap(val_bin, dtype=np.uint16, mode="r") if val_bin.is_file() else None
    if train_mm is not None and args.mode in ("train", "fim-rl") and device.type == "cuda":
        try:
            avail_kb = int(
                next((ln.split()[1] for ln in Path("/proc/meminfo").read_text().splitlines() if ln.startswith("MemAvailable:")), "0")
            )
            if avail_kb >= 20 * 1024 * 1024:
                train_mm._mmap.madvise(mmap.MADV_WILLNEED)
                _ = int(train_mm[::2048].astype(np.uint64).sum())
                print(f"[HOST-RAM] Pre-warmed {pretrain_bin.stat().st_size / (1024**3):.2f} GiB pretrain shard into DDR4 page cache.", flush=True)
        except Exception:
            pass

    model = ModernTransformerLM(mcfg).to(device=device, dtype=torch.bfloat16 if device.type == "cuda" else torch.float32)

    init_path = args.checkpoint
    if init_path is None and spec.get("init_from"):
        cand = REPO_ROOT / spec["init_from"]
        if cand.is_file():
            init_path = cand

    start_step = 0
    best_loss = 999.0
    resume_opt_sd: dict[str, Any] | None = None
    latest_pt = ckpt_dir / "latest.pt"
    prev_pt = ckpt_dir / "latest.pt.prev"
    resume_src: Path | None = None
    for cand_pt in (latest_pt, prev_pt):
        if cand_pt.is_file():
            try:
                ckpt = torch.load(cand_pt, map_location="cpu", weights_only=False)
                model.load_state_dict({k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()})
                start_step = int(ckpt.get("step", 0))
                # Only inherit best_loss when checkpoint came from real val eval tracking
                best_loss = float(ckpt.get("best_val_loss", 999.0)) if ckpt.get("last_val_loss") is not None else 999.0
                resume_opt_sd = ckpt.get("optimizer_state_dict")
                if isinstance(ckpt.get("rng_state"), dict):
                    rng_d = ckpt["rng_state"]
                    if "torch" in rng_d:
                        torch.set_rng_state(rng_d["torch"])
                    if "numpy" in rng_d:
                        np.random.set_state(rng_d["numpy"])
                resume_src = cand_pt
                break
            except Exception as exc:
                print(f"[WARN] Could not load {cand_pt}: {exc}", flush=True)

    if resume_src is not None:
        print(f"Resumed {spec['id']} from {resume_src} (step={start_step}, opt_state={'yes' if resume_opt_sd else 'warmup'})", flush=True)
    elif init_path is not None and init_path.is_file():
        ckpt = torch.load(init_path, map_location="cpu", weights_only=False)
        model.load_state_dict({k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()})
        print(f"Initialized {spec['id']} first-party trunk from {init_path}", flush=True)

    if use_fsdp and world_size >= 2:
        from torch.distributed.fsdp import FullyShardedDataParallel as FSDP
        model = FSDP(model)
    elif device.type == "cuda" and not args.no_compile and hasattr(torch, "compile"):
        raw_m = model
        try:
            for i in range(len(raw_m.blocks)):
                raw_m.blocks[i] = torch.compile(raw_m.blocks[i], dynamic=True)
            print("[ADAPTIVE-GPU] Per-block dynamic torch.compile(dynamic=True) active.", flush=True)
        except Exception as exc:
            print(f"[WARN] torch.compile skipped ({exc}); using eager BF16.", flush=True)

    if offload:
        optimizer: Any = CPUOffloadedAdamW(list(model.parameters()), lr=args.lr)
    else:
        decay_params = [p for p in model.parameters() if p.dim() >= 2]
        nodecay_params = [p for p in model.parameters() if p.dim() < 2]
        optimizer = torch.optim.AdamW(
            [{"params": decay_params, "weight_decay": 0.1}, {"params": nodecay_params, "weight_decay": 0.0}],
            lr=args.lr,
            betas=(0.9, 0.95),
            fused=(device.type == "cuda"),
        )
    if resume_opt_sd is not None:
        try:
            optimizer.load_state_dict(resume_opt_sd)
        except Exception as exc:
            print(f"[WARN] Optimizer state skipped on resume ({exc}); warming up cleanly.", flush=True)

    receipt = enforce_first_party_provenance(
        stage=f"coder_rung_{spec['rung'].lower()}",
        model_name=spec["name"],
        datasets=["opencodeinstruct", "smoltalk", "oasst2", "frozen_commercial"],
        init_from=init_path,
    )
    write_provenance_artifacts(ckpt_dir, receipt)

    total_steps = args.steps if args.steps > 0 else int(plan.get("default_steps", 1500))
    init_mb = max(1, int(plan.get("micro_batch", 1)))
    init_accum = max(1, int(plan.get("grad_accum", 16)))

    tuner = GPUReceptiveTuner(
        device=device,
        initial_mb=init_mb,
        initial_accum=init_accum,
        ctx_len=mcfg.context_len,
        offload_cpu=offload,
        model=model if not hasattr(model, "module") else model.module,
        max_mb=(4 if offload else (8 if exact_params >= 450_000_000 else 10)),
        target_vram_hi=(0.91 if offload else 0.95),
    )
    curriculum = AdaptiveCurriculumScheduler(
        base_lr=args.lr,
        total_steps=total_steps,
        base_seqs=init_mb * init_accum,
    )

    print(
        f"[ENGINE-READY] packed_code_blocks={pack_x.size(0)}x{mcfg.context_len} | "
        f"init_mb={tuner.mb} accum={tuner.accum} | grad_ckpt={mcfg.use_grad_checkpoint} | "
        f"verifiable_tasks={len(UNIT_TEST_TASKS)}",
        flush=True,
    )

    stop_requested = False

    def _on_signal(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        if not stop_requested:
            print(f"\n[SIGNAL {signum}] Completing active step & saving atomic checkpoint...", flush=True)
        stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    enc = tiktoken.get_encoding("gpt2")
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)

    model.train()
    last_gnorm = 0.6
    latest_val_loss: float | None = None
    tokens_seen = 0

    for step in range(start_step + 1, total_steps + 1):
        t_step = time.perf_counter()
        cur_lr = curriculum.compute_lr(step, start_step, tuner.mb * tuner.accum, last_gnorm)
        for pg in optimizer.param_groups:
            pg["lr"] = cur_lr

        # Retry cleanly if scaling micro_batch ever triggers a CUDA OOM boundary
        while True:
            if isinstance(optimizer, CPUOffloadedAdamW):
                optimizer.zero_grad()
            else:
                optimizer.zero_grad(set_to_none=True)
            step_loss = 0.0
            stream_losses: dict[str, list[float]] = {"pretrain": [], "code_fim": []}
            step_accum = tuner.accum
            step_mb = tuner.mb
            try:
                for a_idx in range(step_accum):
                    stream = curriculum.choose_stream(train_mm is not None and spec["init_mode"] == "scratch", step, a_idx)
                    batch_block_ids: list[int] = []
                    if stream == "code_fim" and curriculum.self_taught_pool and (a_idx % 5 == 0):
                        # Pack verified self-taught snippets to full ctx_len blocks and backfill remaining rows
                        replay_ex = random.choices(curriculum.self_taught_pool, k=max(step_mb * 6, 12))
                        px_s, py_s = _pack_examples_to_blocks(
                            replay_ex, mcfg.context_len, pad_token=enc.eot_token, allow_empty=True
                        )
                        n_packed = min(step_mb, int(px_s.size(0)))
                        if n_packed >= step_mb:
                            xb = px_s[:step_mb].to(torch.long).to(device)
                            yb = py_s[:step_mb].to(torch.long).to(device)
                        else:
                            fb_x, fb_y, batch_block_ids = _sample_packed_code_batch(
                                pack_x, pack_y, step_mb - n_packed, device, hard_pool=curriculum.hard_code_pool
                            )
                            if n_packed > 0:
                                xb = torch.cat([px_s[:n_packed].to(torch.long).to(device), fb_x], dim=0)
                                yb = torch.cat([py_s[:n_packed].to(torch.long).to(device), fb_y], dim=0)
                            else:
                                xb, yb = fb_x, fb_y
                    elif stream == "code_fim":
                        xb, yb, batch_block_ids = _sample_packed_code_batch(
                            pack_x, pack_y, step_mb, device, hard_pool=curriculum.hard_code_pool
                        )
                    else:
                        assert train_mm is not None
                        xb, yb = _sample_memmap_batch(train_mm, mcfg.context_len, step_mb, device)
                    with torch.amp.autocast("cuda", dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
                        _, loss, _ = model(xb, yb, ce_chunk_size=1024)
                    assert loss is not None
                    (loss / step_accum).backward()
                    lval = float(loss.item())
                    step_loss += lval / step_accum
                    stream_losses[stream].append(lval)
                    if batch_block_ids:
                        curriculum.update_hard_blocks(batch_block_ids, lval)
                break
            except torch.cuda.OutOfMemoryError:
                if not tuner.handle_oom():
                    raise

        for sname, svals in stream_losses.items():
            if svals:
                curriculum.update(sname, sum(svals) / len(svals), last_gnorm)

        mean_reward = 0.0
        run_rl_now = (args.mode == "fim-rl") or (step % curriculum.rl_every == 0 and spec["id"] != "symon-coder-a")
        if run_rl_now:
            _, mean_reward, rl_applied = _run_rl_step(
                model if not hasattr(model, "module") else model.module,
                enc,
                device,
                ctx_limit=mcfg.context_len,
                self_taught_pool=curriculum.self_taught_pool,
                curriculum=curriculum,
                loss_weight=0.25,
            )
            if rl_applied:
                curriculum.rl_nonzero_hits += 1
            if mean_reward > 0:
                curriculum.rl_passes += 1

        if isinstance(optimizer, CPUOffloadedAdamW):
            gnorm = optimizer.step()
        else:
            gnorm = float(torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0).item())
            optimizer.step()
        last_gnorm = gnorm

        if device.type == "cuda":
            torch.cuda.synchronize(device)
        dt = time.perf_counter() - t_step
        step_tokens = step_mb * step_accum * mcfg.context_len
        tokens_seen += step_tokens
        tok_per_sec = step_tokens / max(dt, 1e-6)

        curriculum.update("pretrain" if train_mm is not None else "code_fim", step_loss, gnorm)
        curriculum.step_adaptation(step, step_loss)
        if not args.no_adapt and step >= start_step + 4 and (step % 8 == 0):
            tuner.adapt(step, tok_per_sec)

        if step == start_step + 1 or step % 5 == 0 or step == total_steps or stop_requested:
            vram_alloc_gb = torch.cuda.max_memory_allocated(device) / (1024**3) if device.type == "cuda" else 0.0
            vram_res_gb = torch.cuda.max_memory_reserved(device) / (1024**3) if device.type == "cuda" else 0.0
            vram_str = f"{vram_alloc_gb:.2f}/{vram_res_gb:.2f} GB" if vram_res_gb > 0 else f"{vram_alloc_gb:.2f} GB"
            print(
                f"step {step:5d}/{total_steps} | loss {step_loss:.4f} | lr {cur_lr:.2e} | reward {mean_reward:+.2f} | "
                f"gnorm {gnorm:.2f} | {tok_per_sec:,.0f} tok/s | VRAM {vram_str} | {dt:.1f}s/step | "
                f"mb={step_mb} accum={step_accum} gc={int(mcfg.use_grad_checkpoint)} code={int(round(curriculum.code_ratio*100))}% hard={len(curriculum.hard_code_pool)}",
                flush=True,
            )

        eff_save_every = min(args.save_every, 40) if exact_params >= 2_000_000_000 else args.save_every
        eff_val_every = min(100, eff_save_every) if exact_params >= 2_000_000_000 else 100
        if val_mm is not None and (step % eff_val_every == 0 or step == total_steps):
            val_loss = _evaluate_val_loss(model, val_mm, mcfg.context_len, device, batches=4)
            if val_loss is not None:
                latest_val_loss = val_loss
                ppl = math.exp(min(20.0, val_loss))
                print(
                    f"[EVAL step {step}] val_loss {val_loss:.4f} (ppl {ppl:.1f}) | tokens_seen {tokens_seen / 1e6:.2f}M",
                    flush=True,
                )
                if val_loss < best_loss:
                    best_loss = val_loss
        elif val_mm is None and step_loss < best_loss:
            best_loss = step_loss

        if step % eff_save_every == 0 or step == total_steps or stop_requested:
            _save_rung_checkpoint(
                ckpt_dir=ckpt_dir,
                model=model,
                optimizer=optimizer,
                mcfg=mcfg,
                spec=spec,
                step=step,
                best_loss=best_loss,
                tuner=tuner,
                curriculum=curriculum,
                val_loss=latest_val_loss,
            )

        if stop_requested:
            print(f"[SAFE STOP] Checkpoint flushed cleanly at step {step}/{total_steps}.", flush=True)
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
