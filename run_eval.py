import json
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

  