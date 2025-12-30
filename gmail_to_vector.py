import os
import logging
import base64
from dotenv import load_dotenv

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from sentence_transformers import SentenceTransformer
from pinecone import Pinecone


# ---------------- Logging ----------------
logging.basicConfig(
    filename="pipeline.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

load_dotenv()

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME")

pc = Pinecone(api_key=PINECONE_API_KEY)
index = pc.Index(INDEX_NAME)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
model = SentenceTransformer("sentence-transformers/all-mpnet-base-v2")


# ---------------- Gmail Auth ----------------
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

        logging.info("Gmail authentication success")
        return build("gmail", "v1", credentials=creds)

    except Exception as e:
        logging.error(f"Gmail Authentication Failed: {e}")
        return None


# ---------------- Decode Body ----------------
import re
from bs4 import BeautifulSoup

def decode_body(message):
    try:
        payload = message.get("payload", {})

        # 1️⃣ If multipart
        if "parts" in payload:
            for part in payload["parts"]:
                mime = part.get("mimeType", "")

                data = part.get("body", {}).get("data")
                if not data:
                    continue

                decoded = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")

                # Prefer text/plain
                if mime == "text/plain":
                    return decoded

                # Fallback to HTML → strip tags
                if mime == "text/html":
                    soup = BeautifulSoup(decoded, "html.parser")
                    text = soup.get_text(separator="\n")
                    text = re.sub(r"\n\s*\n", "\n\n", text).strip()
                    return text

        # 2️⃣ Single-part emails
        data = payload.get("body", {}).get("data")
        if data:
            decoded = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")
            return decoded

        return None

    except Exception as e:
        logging.error(f"Body decode failed: {e}")
        return None


# ---------------- Fetch Emails ----------------
def fetch_emails(limit=100):
    service = gmail_service()
    if not service:
        return []

    try:
        results = service.users().messages().list(userId="me", maxResults=limit).execute()
        messages = results.get("messages", [])

        emails = []

        for msg in messages:
            try:
                message = service.users().messages().get(userId="me", id=msg["id"]).execute()
                headers = message.get("payload", {}).get("headers", [])

                subject = sender = date_val = None
                for h in headers:
                    if h["name"] == "Subject":
                        subject = h["value"]
                    if h["name"] == "From":
                        sender = h["value"]
                    if h["name"] == "Date":
                        date_val = h["value"]

                body = decode_body(message)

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

        logging.info(f"Fetched {len(emails)} emails")
        return emails

    except Exception as e:
        logging.error(f"Gmail fetch failed: {e}")
        return []


# ---------------- Store to Pinecone ----------------
def push_to_pinecone(emails):
    vectors = []

    def safe(val):
        return val if val is not None else "None"

    for mail in emails:
        try:
            text_content = f"""
    Subject: {safe(mail['subject'])}
    From: {safe(mail['sender'])}
    Date: {safe(mail['date'])}
    Body: {safe(mail['body'])}
"""

            embedding = model.encode(text_content).tolist()

            vectors.append({
                "id": mail["email_id"],
                "values": embedding,
                "metadata": {
                    "subject": safe(mail["subject"]),
                    "sender": safe(mail["sender"]),
                    "date": safe(mail["date"]),
                    "body": safe(mail["body"])
                }
            })

        except Exception as e:
            logging.error(f"Embedding failed for {mail.get('email_id', 'unknown')}: {e}")

    try:
        print("➡️ Uploading to Pinecone...")
        index.upsert(vectors=vectors, namespace="gmail")
        logging.info("Successfully pushed to Pinecone")
        print("✅ Emails stored in Pinecone")
    except Exception as e:
        logging.error(f"Pinecone upsert failed: {e}")
        print("❌ Pinecone store failed")
        print("Error:", e)


if __name__ == "__main__":
    print("🔄 Fetching Emails & Storing to Pinecone...")
    emails = fetch_emails(limit=50)

    if not emails:
        print("⚠️ No Emails Found")
    else:
        push_to_pinecone(emails)
        print("🎯 Done")
