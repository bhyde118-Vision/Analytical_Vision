class NotificationService:
    def send_test_email(self, recipient: str) -> dict:
        return {"success": False, "message": f"Email sending not implemented yet for {recipient}"}

    def send_test_sms(self, recipient: str) -> dict:
        return {"success": False, "message": f"SMS sending not implemented yet for {recipient}"}