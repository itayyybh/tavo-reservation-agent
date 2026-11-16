import json
import sys
import anthropic
from dotenv import load_dotenv
import handlers
from evaluate import run_case, grade_case
load_dotenv()

CLIENT = anthropic.Anthropic()
TOOLS_PATH = "data/tools.json"
RESTAURANT_PATH = "data/restaurant.json"
GOLDEN_SET = "eval/conversations.json"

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

for case in golden_set:
  result = run_case(case, CLIENT, tools, restaurant)
  failes = grade_case(case, result)

  if failes:
    print(f"❌ {case['id']}")
    for reply in result["replies"]:
      print(reply)
    for failure in failes:
      print(f"   - {failure}")

  else:
    print(f"✅ {case['id']}")
    passed += 1

print(f"\nPassed {passed}/{len(golden_set)}")

  