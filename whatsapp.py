def parse_incoming(payload):
    results = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                if message.get("type", "") != "text":
                    continue
                results.append(
                    {
                        "id": message["id"],
                        "from": message["from"],
                        "text": message.get("text", {}).get("body", ""),
                    }
                )
    return results


def build_reply(to, text):
    return {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": text},
    }

def first_time(message_id, seen):
    if message_id in seen:
        return False
    else:
        seen.add(message_id)
        return True
