import os
import logging
import base64
from dotenv import load_dotenv
from groq import Groq

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from bs4 import BeautifulSoup
import re
import json

# ---------------- Setup ---------------- #
load_dotenv()

logging.basicConfig(
    filename="priority_inbox.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

groq_client = Groq(api_key=GROQ_API_KEY)


# ---------------- Gmail Auth ---------------- #
def gmail_service():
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

        return build("gmail", "v1", credentials=creds)

    except Exception as e:
        logging.error(f"Gmail Auth Failed: {e}")
        return None


# ---------------- Decode Email Body ---------------- #
def decode_body(message):
    try:
        payload = message.get("payload", {})

        # Handle multi-part emails
        if "parts" in payload:
            for part in payload["parts"]:
                mime = part.get("mimeType", "")
                data = part.get("body", {}).get("data")
                if not data:
                    continue

                decoded = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")

                if mime == "text/plain":
                    return decoded

                if mime == "text/html":
                    soup = BeautifulSoup(decoded, "html.parser")
                    text = soup.get_text("\n")
                    text = re.sub(r"\n\s*\n", "\n\n", text).strip()
                    return text

        # Single part emails
        data = payload.get("body", {}).get("data")
        if data:
            decoded = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")
            return decoded

        return "None"

    except Exception as e:
        logging.error(f"Body decode failed: {e}")
        return "None"


# ---------------- Fetch Emails ---------------- #
def fetch_recent_emails(limit=12):
    service = gmail_service()
    if not service:
        return []

    try:
        results = service.users().messages().list(
            userId="me",
            maxResults=limit
        ).execute()

        messages = results.get("messages", [])
        emails = []

        for msg in messages:
            try:
                m = service.users().messages().get(
                    userId="me",
                    id=msg["id"]
                ).execute()

                headers = m.get("payload", {}).get("headers", [])
                subject = sender = date_val = None

                for h in headers:
                    if h["name"] == "Subject":
                        subject = h["value"]
                    if h["name"] == "From":
                        sender = h["value"]
                    if h["name"] == "Date":
                        date_val = h["value"]

                body = decode_body(m)

                emails.append({
                    "subject": subject or "None",
                    "sender": sender or "None",
                    "date": date_val or "None",
                    "body": (body[:350] + "...") if body else "None"
                })

            except Exception as e:
                logging.error(f"Email fetch failed: {e}")

        # ---- Filter duplicates + useless promos ---- #
        filtered = []
        seen_subjects = set()

        for e in emails:
            subject_key = (e["subject"] or "").strip().lower()

            if subject_key in seen_subjects:
                continue

            seen_subjects.add(subject_key)

            # skip obvious spam / promos before AI
            if any(x in subject_key for x in [
                "unsubscribe", "newsletter", "promo", "offer", "deal"
            ]):
                continue

            filtered.append(e)

        return filtered

    except Exception as e:
        logging.error(f"Gmail fetch error: {e}")
        return []


# ---------------- AI Priority Classification ---------------- #
def classify_priority(emails):
    if not emails:
        return "No emails found."

    context = ""
    for e in emails:
        context += f"""
Subject: {e['subject']}
Sender: {e['sender']}
Date: {e['date']}
Body: {e['body']}
----------------------------
"""

    prompt = f"""
You are an AI Gmail Priority Inbox Assistant.

Classify each email into EXACTLY one of these categories:
URGENT – interview, deadlines, bank/security alerts, OTP, meetings soon
IMPORTANT – job updates, academic mails, results, notifications
NORMAL – personal updates, useful newsletters
LOW – ads, promotions, spam

Return STRICT JSON only.
Format:
[
  {{
    "subject": "",
    "priority": "Urgent / Important / Normal / Low",
    "reason": ""
  }}
]

Rules:
- No extra text
- No markdown
- No commentary
- Use ONLY given emails
- Be strict
Emails:
{context}
"""

    try:
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}]
        )

        return response.choices[0].message.content

    except Exception as e:
        return f"AI Priority Classification Failed: {e}"


# ---------------- MAIN ---------------- #
if __name__ == "__main__":
    print("📬 AI Priority Inbox Processing...")

    emails = fetch_recent_emails(limit=15)

    if not emails:
        print("⚠️ No emails found")
    else:
        result = classify_priority(emails)

        print("\n===== 📌 AI PRIORITY INBOX JSON =====\n")
        print(result)

        # optional: try parse JSON to verify it's valid
        try:
            parsed = json.loads(result)
            print("\nJSON Parsed Successfully ✔️")
        except:
            print("\n⚠️ AI returned non-JSON text. But still printed above.")
        print("\n================================\n")
