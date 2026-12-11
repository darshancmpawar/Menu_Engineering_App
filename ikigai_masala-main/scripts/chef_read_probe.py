"""One model call, printed in full: why "Ask the chef" is failing on every day.

The planner can only say "rate limited" or "HTTP 503" per day. Google's
response BODY says which quota, which model and which key — and the API
swallows it at WARNING level on a server whose logs may not be to hand. Run
this on the same host, with the same environment, as the API:

    python scripts/chef_read_probe.py

It makes ONE real call with the configured key and model (not three per day,
so it cannot itself exhaust anything) and prints the effective config, the
status and the body. Reuses `_post_model`, so what it exercises is exactly
what the chef's read exercises.
"""

from __future__ import annotations

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import explain_llm as x  # noqa: E402


def main() -> int:
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    print(f'EXPLAIN_LLM_ENABLED        {x.ENABLED}')
    print(f'EXPLAIN_CHEF_READ_ENABLED  {x.CHEF_READ_ENABLED}')
    print(f'EXPLAIN_LLM_API_KEY        {"set, " + str(len(x.API_KEY)) + " chars, ends " + x.API_KEY[-4:] if x.API_KEY else "NOT SET"}')
    print(f'overview model             {x.MODEL}')
    print(f'chef read model            {x.CHEF_READ_MODEL}')
    print(f'timeout                    {x.TIMEOUT}s')
    print(f'endpoint                   {x.ENDPOINT.format(model=x.CHEF_READ_MODEL)}')
    print()
    outcome: dict = {}
    raw = x._post_model('Reply with JSON only.',
                        [{'role': 'user', 'parts': [{'text': '{"say":"ok"}'}]}],
                        model=x.CHEF_READ_MODEL, max_tokens=64, temperature=0.0,
                        tag='probe', outcome=outcome)
    print()
    print(f'outcome  {outcome.get("kind")} {outcome.get("detail") or ""}')
    print(f'reply    {(raw or "")[:200]!r}')
    return 0 if outcome.get('kind') == 'ok' else 1


if __name__ == '__main__':
    raise SystemExit(main())
