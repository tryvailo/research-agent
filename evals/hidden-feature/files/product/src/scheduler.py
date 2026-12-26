from reminders import due_reminders


def run_daily(invoices, today, mailer):
    for invoice in due_reminders(invoices, today):
        mailer.send(invoice.client_email, "Напоминание об оплате счёта %s" % invoice.number)
