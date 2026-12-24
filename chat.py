import json
import anthropic
from datetime import datetime
import agent
import handlers
from dotenv import load_dotenv
load_dotenv()

CLIENT = anthropic.Anthropic()
TOOLS_PATH = "data/tools.json"
RESTAURANT_PATH = "data/restaurant.json"

def load_path(path):
  with open(path, "r", encoding="utf-8") as f:
    return json.load(f)

tools = load_path(TOOLS_PATH)
restaurant = load_path(RESTAURANT_PATH)
tools = handlers.with_faq_topics(tools, restaurant)
now = handlers.israel_now()
system_prompt = agent.build_system_prompt(restaurant, now)

store = []
conversation = []

while True:
  guest_line = input("Guest: ")
  if guest_line == "quit":
    break
  conversation.append({"role": "user", "content": guest_line})
  agent_line = agent.run_turn(messages=conversation, system=system_prompt, client=CLIENT, tools=tools, restaurant=restaurant, store=store, now=handlers.israel_now())
  print(f"Bot: {agent_line}")
print(store)




