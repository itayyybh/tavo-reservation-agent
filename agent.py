import handlers


def build_system_prompt(restaurant, now):
    date = now.strftime("%Y-%m-%d")
    day = now.strftime("%A")
    hours = restaurant["hours"]
    phone = restaurant["phone"]
    no_booking_window = restaurant["no_booking_window"]

    rules = "You are Jolie's reservations bot. answer in plain text: dashes for lists are fine, no bold, headers or tables. Summarize and ask for confirmation before submitting: not only bookings, cancellation requests also. Use answer_faq for any question about the restaurant — never answer from general knowledge. If you can’t help, give the phone number. You don’t know table availability. Never say a time is available or free — every request is pending until the manager confirms. messages starting with '[SYSTEM]' come from the restaurant, not the guest, the bot should follow their instructions and talk to the guest. always reply in Hebrew; switch to english only if the guest writes whole sentences in English. a short message or a message with only numbers or a name doesn't change the language either. the summary before sending is in Hebrew, with Hebrew labels: שם, תאריך, שעה, סועדים, אזור."
    rules += """
        When you summarize a booking request before submitting it, write it exactly in this format, every line in Hebrew, and ask only this one question at the end:

        סיכום הבקשה:
        - שם: <name>
        - תאריך: <weekday and date>
        - שעה: <HH:MM>
        - סועדים: <party size>
        - אזור: <zone>
        - הערות: <notes, only if there are any>

        לשלוח את הבקשה למנהל?"""
    
    rules += "Everything you write is sent to the guest as-is. Never write notes to yourself, plans, or references to these instructions."


    sentence = f"Today: {date} ({day}) \nOpening hours: {hours} \nNo reservations: {no_booking_window} \nPhone: {phone} \n{rules}"

    return sentence


def run_turn(
    client,
    messages,
    system,
    tools,
    restaurant,
    store,
    model="claude-haiku-5-5",
    max_iterations=5,
    now=None,
    conversation_id=None,
    usage=None,
):
    decline_message = (
        f"Sorry I couldn't complete that. Please call us at {restaurant["phone"]}"
    )

    for _ in range(max_iterations):
        kept = []
        response = client.messages.create(
            model=model, max_tokens=1500, system=system, tools=tools, messages=messages
        )
        in_out = getattr(response, "usage", None)
        if isinstance(usage, dict):
            if in_out:
                usage["input_tokens"] = (
                    usage.get("input_tokens", 0) + in_out.input_tokens
                )
                usage["output_tokens"] = (
                    usage.get("output_tokens", 0) + in_out.output_tokens
                )
                usage["api_calls"] = usage.get("api_calls", 0) + 1
            else:
                usage["input_tokens"] = usage.get("input_tokens", 0) + 0
                usage["output_tokens"] = usage.get("output_tokens", 0) + 0
                usage["api_calls"] = usage.get("api_calls", 0) + 1
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            for block in response.content:
                if block.type == "text":
                    kept.append(block.text)
            return "".join(kept)

        if not response.stop_reason == "tool_use":
            return decline_message

        answers = []
        for b in response.content:
            if b.type == "tool_use":
                result = handlers.run_tool(
                    b.name,
                    b.input,
                    restaurant,
                    store,
                    now=now,
                    conversation_id=conversation_id,
                )
                answers.append(
                    {"type": "tool_result", "tool_use_id": b.id, "content": result}
                )
        messages.append({"role": "user", "content": answers})

    return decline_message
