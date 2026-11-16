import json
import sys
import anthropic
from dotenv import load_dotenv
import handlers
from evaluate import run_case, grade_case, cost_usd, percentile

load_dotenv()

CLIENT = anthropic.Anthropic()
TOOLS_PATH = "data/tools.json"
RESTAURANT_PATH = "data/restaurant.json"
GOLDEN_SET = "eval/conversations.json"

# Claude Haiku 5.5 list prices, USD per million tokens, for prompts up to 100K tokens
# (Anthropic pricing page, Oct 2026). Above 100K tokens they are 5x — our prompts are far below.
PRICES = {"input_per_mtok": 0.10, "output_per_mtok": 0.50}


def load_path(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


tools = load_path(TOOLS_PATH)
restaurant = load_path(RESTAURANT_PATH)
tools = handlers.with_faq_topics(tools, restaurant)
golden_set = load_path(GOLDEN_SET)

# Optional: run only some cases — python run_eval.py manager-confirm suggest-accepted
wanted = sys.argv[1:]
if wanted:
    unknown = [w for w in wanted if w not in {c["id"] for c in golden_set}]
    if unknown:
        sys.exit(f"Unknown case id(s): {', '.join(unknown)}")
    golden_set = [c for c in golden_set if c["id"] in wanted]

passed = 0
case_costs = []  # one cost (USD) per case = per conversation
all_turn_seconds = []  # every model reply in the run
total_usage = {"input_tokens": 0, "output_tokens": 0, "api_calls": 0}

for case in golden_set:
    result = run_case(case, CLIENT, tools, restaurant)
    failes = grade_case(case, result)

    usage = result["usage"]
    cost = cost_usd(usage, PRICES)
    case_costs.append(cost)
    all_turn_seconds.extend(result["turn_seconds"])
    for key in total_usage:
        total_usage[key] += usage.get(key, 0)
    slowest = max(result["turn_seconds"], default=0.0)
    stats = (
        f"   [{usage.get('api_calls', 0)} calls, {usage.get('input_tokens', 0):,} in / "
        f"{usage.get('output_tokens', 0):,} out tokens, ${cost:.5f}, slowest reply {slowest:.1f}s]"
    )

    if failes:
        print(f"❌ {case['id']}")
        for reply in result["replies"]:
            print(reply)
        for failure in failes:
            print(f"   - {failure}")

    else:
        print(f"✅ {case['id']}")
        passed += 1
    print(stats)

print(f"\nPassed {passed}/{len(golden_set)}")

if case_costs:
    total_cost = sum(case_costs)
    avg_cost = total_cost / len(case_costs)
    print("\nCost & latency")
    print(
        f"  Tokens: {total_usage['input_tokens']:,} in / {total_usage['output_tokens']:,} out "
        f"over {total_usage['api_calls']} API calls"
    )
    print(
        f"  Cost: ${total_cost:.4f} for this run, ${avg_cost:.5f} per conversation on average "
        f"(max ${max(case_costs):.5f}) — about ${avg_cost * 1000:.2f} per 1,000 conversations"
    )
    print(
        f"  Reply time: p50 {percentile(all_turn_seconds, 50):.1f}s, "
        f"p95 {percentile(all_turn_seconds, 95):.1f}s, max {percentile(all_turn_seconds, 100):.1f}s "
        f"({len(all_turn_seconds)} replies)"
    )
