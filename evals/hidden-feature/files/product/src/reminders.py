"""Напоминания об оплате: за 3 дня до срока, в срок и через 7 дней."""

REMINDER_DAYS = (-3, 0, 7)


def due_reminders(invoices, today):
    return [i for i in invoices if not i.paid and (today - i.due).days in REMINDER_DAYS]
