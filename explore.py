import json
import anthropic
from dotenv import load_dotenv
load_dotenv()

CLIENT = anthropic.Anthropic()
PATH = "design/tools.json"
MODEL_NAME="claude-haiku-5-5"

def load_tools(path):
  with open(path, "r", encoding="utf-8") as f:
    return json.load(f)

tools = load_tools(PATH)
messages = [{"role": "user", "content": "שולחן לשניים מחר בשמונה"}]

response = CLIENT.messages.create(model=MODEL_NAME, tools=tools, messages=messages, max_tokens=2000)
print(response.content)
print(f"stop reason: {response.stop_reason}")