from flask import request

from data.language import translate


STATUSES = {
    "new": "New enquiry",
    "quoted": "Quote pending",
    "in_progress": "In progress",
    "ready": "Ready",
    "completed": "Completed",
    "cancelled": "Cancelled",
}


def order_fields(description_label="Description"):
    fields = {
        "customer": ("Name", 100),
        "contact": ("Phone or email", 150),
        "description": (description_label, 2000),
    }
    values = {name: request.form.get(name, "").strip() for name in fields}
    for name, (label, limit) in fields.items():
        if not 1 <= len(values[name]) <= limit:
            return values, translate("Enter {field} (up to {limit} characters).").format(
                field=translate(label), limit=limit
            )
    return values, None
