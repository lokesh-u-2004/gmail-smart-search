import os
import base64
import logging
from dotenv import load_dotenv

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

load_dotenv()

# ---------- Logging Setup ----------
logging.basicConfig(
    filename="gmail_fetch.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def gmail_service():
    """Authenticate Gmail and return service"""
    creds = None

    try:
        if os.path.exists("token.json"):
            creds = Credentials.from_authorized_user_file("token.json", SCOPES)

        if not creds or not creds.valid:
            logging.info("Generating new OAuth token...")
            flow = InstalledAppFlow.from_client_secrets_file(
                "credentials.json", SCOPES
            )
            creds = flow.run_local_server(port=0)

            with open("token.json", "w") as token:
                token.write(creds.to_json())

        service = build("gmail", "v1", credentials=creds)
        logging.info("Gmail Authentication Successful")
        return service

    except Exception as e:
        logging.error(f"Gmail Authentication Failed: {e}")
        print("❌ Gmail Authentication Failed. Check logs.")
        return None


def decode_email_body(message):
    """Decode email body safely"""
    try:
        parts = message.get("payload", {}).get("parts", [])
        if parts:
            for part in parts:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", None)
                    if data:
                        text = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")
                        return text

        data = message.get("payload", {}).get("body", {}).get("data", None)
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", "ignore")

        return None

    except Exception as e:
        logging.error(f"Error decoding email body: {e}")
        return None


def fetch_emails():
    """Fetch Gmail Emails"""
    service = gmail_service()
    if service is None:
        return []

    try:
        results = service.users().messages().list(
            userId="me",
            maxResults=20
        ).execute()

        messages = results.get("messages", [])
        emails = []

        for msg in messages:
            try:
                message = service.users().messages().get(
                    userId="me",
                    id=msg["id"]
                ).execute()

                headers = message.get("payload", {}).get("headers", [])

                subject = sender = date_val = None

                for h in headers:
                    if h["name"] == "Subject":
                        subject = h["value"]
                    if h["name"] == "From":
                        sender = h["value"]
                    if h["name"] == "Date":
                        date_val = h["value"]

                body = decode_email_body(message)

                email_data = {
                    "email_id": msg.get("id", None),
                    "subject": subject if subject else None,
                    "sender": sender if sender else None,
                    "date": date_val if date_val else None,
                    "body": body if body else None
                }

                emails.append(email_data)

            except Exception as e:
                logging.error(f"Failed to fetch email {msg['id']}: {e}")

        logging.info(f"Fetched {len(emails)} emails successfully")
        return emails

    except Exception as e:
        logging.error(f"Error fetching Gmail list: {e}")
        print("❌ Failed fetching Gmail list. Check logs.")
        return []


if __name__ == "__main__":
    print("🔄 Fetching emails...")
    emails = fetch_emails()

    if not emails:
        print("⚠️ No emails fetched")
    else:
        print(f"✅ Retrieved {len(emails)} emails\n")

        for i, mail in enumerate(emails[:10], start=1):
            print(f"------ Email {i} ------")
            print(f"ID: {mail['email_id']}")
            print(f"From: {mail['sender']}")
            print(f"Subject: {mail['subject']}")
            print(f"Date: {mail['date']}")
            print(f"Body Preview: {(mail['body'][:200] + '...') if mail['body'] else 'None'}")
            print("\n")
