import handlers

def find_pending(store, request_id):
  for entry in store:
    if entry["id"] == request_id:
      if entry["status"] != "pending":
        return f"ERROR: request #{entry["id"]} is already {entry["status"]}"
      else:
        return entry
  return f"ERROR: no request with #{request_id} found"

def confirm(store, request_id):
  pending = find_pending(store, request_id)
  if isinstance(pending, str):
    return pending
  else:
    pending["status"] = "confirmed"
    return f"request #{pending["id"]} confirmed"

def decline(store, request_id, reason=""):
  pending = find_pending(store, request_id)
  if isinstance(pending, str):
    return pending
  else:
    pending["status"] = "declined"
    if reason:
      pending["decline_reason"] = reason
    return f"request #{pending["id"]} is declined"

def suggest_time(store, request_id, new_time, restaurant, now=None):
  pending = find_pending(store, request_id)
  if isinstance(pending, str):
    return pending
  if pending["type"] != "booking":
    return "ERROR: cant suggest time for a cancellation"
  entry_copy = pending.copy()
  entry_copy["time"] = new_time
  errors = handlers.validate_booking(entry_copy, restaurant, now=now)
  if errors:
    return "ERROR: " + "; ".join(errors)
  else:
    pending["status"] = "suggested"
    pending["suggested_time"] = new_time
    return f"request #{pending["id"]}: suggested {pending["suggested_time"]} to the guest"

  

