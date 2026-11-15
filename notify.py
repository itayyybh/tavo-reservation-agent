def event_message(entry):

    if entry["type"] == "booking":
        if entry["status"] == "confirmed":
            return f"[SYSTEM] #{entry["id"]} {entry["status"]}. {entry["date"]}, {entry["time"]}, Tell the guest their booking is confirmed."

        elif entry["status"] == "declined":
            decline_reason = entry.get("decline_reason", "")
            if decline_reason:
                return f"[SYSTEM] #{entry["id"]} {entry["status"]}. tell the guest their request was declined, Apologize and give Reason: {decline_reason}. offer a different time or date. or suggest calling"
            return f"[SYSTEM] #{entry["id"]} {entry["status"]}. tell the guest their request was declined, Apologize and offer a different time or date. or suggest calling"

        elif entry["status"] == "suggested":
            return f"[SYSTEM] #{entry["id"]} {entry["status"]} {entry["time"]}, manager suggests {entry["suggested_time"]}, ask the guest if it works"

    elif entry["type"] == "cancellation":
        if entry["status"] == "confirmed":
            return f"[SYSTEM] cancellation #{entry["id"]} {entry["status"]}, tell the guest their cancellation is confirmed"

        elif entry["status"] == "declined":
            return f"[SYSTEM] cancellation #{entry["id"]} {entry["status"]}, tell the guest their cancellation couldn't be processed and suggest calling"

    raise ValueError(f"no event for status {entry["status"]}")
