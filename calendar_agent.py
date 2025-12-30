import os
import logging
import base64
from dotenv import load_dotenv
from groq import Groq
from bs4 import BeautifulSoup
import re
from datetime import datetime
from dateutil import parser

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


load_dotenv()

logging.basicConfig(
    filename="calendar_agent.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar"
]

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
groq_client = Groq(api_key=GROQ_API_KEY)


# -------- Gmail + Calendar Auth -------- #
def google_services():
    try:
        creds = None

        if os.path.exists("token.json"):
            creds = Credentials.from_authorized_user_file("token.json", SCOPES)

        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(
                "credentials.json", SCOPES
            )
            creds = flow.run_local_server(port=0)
            with open("token.json", "w") as token:
                token.write(creds.to_json())

        gmail = build("gmail", "v1", credentials=creds)
        calendar = build("calendar", "v3", credentials=creds)

        return gmail, calendar

    except Exception as e:
        logging.error(f"Google Auth Failed: {e}")
        return None, None


# -------- Decode Gmail Body -------- #
def decode_body(msg):
    try:
        payload = msg.get("payload", {})

        if "parts" in payload:
            for part in payload["parts"]:
                data = part.get("body", {}).get("data")
                if not data:
                    continue
                html = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")
                soup = BeautifulSoup(html, "html.parser")
                text = soup.get_text("\n")
                return re.sub(r"\n\s+\n", "\n", text).strip()

        data = payload.get("body", {}).get("data")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", "ignore")

        return "None"

    except Exception as e:
        logging.error(f"Decode failed: {e}")
        return "None"


# -------- Fetch Recent Emails -------- #
def fetch_recent_mails(limit=15):
    gmail, _ = google_services()
    if not gmail:
        return []

    try:
        result = gmail.users().messages().list(
            userId="me", maxResults=limit
        ).execute()

        messages = result.get("messages", [])
        emails = []

        for m in messages:
            data = gmail.users().messages().get(userId="me", id=m["id"]).execute()
            headers = data.get("payload", {}).get("headers", [])

            subject = sender = date_val = None
            for h in headers:
                if h["name"] == "Subject":
                    subject = h["value"]
                if h["name"] == "From":
                    sender = h["value"]
                if h["name"] == "Date":
                    date_val = h["value"]

            body = decode_body(data)

            emails.append({
                "subject": subject or "None",
                "sender": sender or "None",
                "date": date_val or "None",
                "body": body
            })

        return emails

    except Exception as e:
        logging.error(f"Fetch failed: {e}")
        return []


# -------- AI Extract Event Details -------- #
import json

def extract_event(email):
    prompt = f"""
You are an AI Google Calendar Assistant.

From this email determine if there is an event
(Meeting, Interview, Class, Webinar, Reminder).

RETURN ONLY VALID JSON.
NO explanation. NO markdown. NO ```.

Respond exactly like this:
{{
 "is_event": true/false,
 "title": "string",
 "datetime": "YYYY-MM-DD HH:MM",
 "link": "url or empty string"
}}

Email:
Subject: {email['subject']}
Body: {email['body']}
"""

    try:
        res = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0
        )

        raw = res.choices[0].message.content.strip()

        # remove code fences if LLM adds them
        if raw.startswith("```"):
            raw = raw.strip("`")

        data = json.loads(raw)

        # Minimal sanity check
        if "is_event" not in data:
            raise ValueError("Missing key")

        return data

    except Exception as e:
        logging.error(f"AI extraction failed: {e}")
        return None

# -------- Add to Google Calendar -------- #
def create_calendar_event(event):
    _, calendar = google_services()
    if not calendar:
        return

    try:
        start = parser.parse(event["datetime"])
        end = start.replace(hour=start.hour + 1)

        event_body = {
            "summary": event["title"],
            "start": {"dateTime": start.isoformat(), "timeZone": "Asia/Kolkata"},
            "end": {"dateTime": end.isoformat(), "timeZone": "Asia/Kolkata"},
        }

        if event["link"]:
            event_body["description"] = event["link"]
            event_body["location"] = event["link"]

        calendar.events().insert(calendarId="primary", body=event_body).execute()
        print("📅 Event Added:", event["title"])

    except Exception as e:
        logging.error(f"Calendar creation failed: {e}")


# -------- MAIN -------- #
if __name__ == "__main__":
    print("📆 AI Calendar Agent Running...")

    emails = fetch_recent_mails(limit=20)

    for mail in emails:
        event = extract_event(mail)

        if event and event["is_event"]:
            create_calendar_event(event)

    print("✅ Done")
