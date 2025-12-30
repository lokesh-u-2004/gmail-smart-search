import os
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer, util
from pinecone import Pinecone
from groq import Groq

load_dotenv()

PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

pc = Pinecone(api_key=PINECONE_API_KEY)
index = pc.Index(INDEX_NAME)

model = SentenceTransformer("sentence-transformers/all-mpnet-base-v2")
groq_client = Groq(api_key=GROQ_API_KEY)


# ---------------- AI QUERY UNDERSTANDING ---------------- #
def expand_query(user_query):
    prompt = f"""
You are an AI Gmail semantic search assistant.
User typed: "{user_query}"

Rewrite it into a highly clear, meaningful semantic search phrase
so embeddings and retrieval work better.

Return ONLY the improved search phrase.
"""

    try:
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}]
        )
        return response.choices[0].message.content.strip()

    except Exception as e:
        print("⚠️ Query expansion failed, using raw query:", e)
        return user_query



# ---------------- VECTOR SEARCH + LOCAL RERANK ---------------- #
def search_emails(query, top_k=20):
    try:
        smart_query = expand_query(query)
        print("\n🧠 AI Interpreted Query:", smart_query)

        query_emb = model.encode(smart_query)

        results = index.query(
            namespace="gmail",
            vector=query_emb.tolist(),
            top_k=top_k,
            include_metadata=True
        )

        matches = results.matches
        if not matches:
            return []

        docs = []
        records = []

        for m in matches:
            md = m.metadata or {}

            body_text = md.get("body", "") or ""
            subject = md.get("subject", "") or ""

            # Create meaningful searchable text blob
            combined_text = f"""
Subject: {subject}
Sender: {md.get('sender','')}
Body: {body_text}
Keywords: scholarship, admission, offer, discount, interview, meeting, reminder
"""

            docs.append(combined_text)
            records.append({
                "subject": subject,
                "sender": md.get("sender", "None"),
                "date": md.get("date", "None"),
                "body": body_text
            })

        # Local semantic rerank (massive accuracy boost)
        doc_embeddings = model.encode(docs)
        scores = util.cos_sim(query_emb, doc_embeddings)[0]

        ranked = sorted(
            zip(scores, records),
            key=lambda x: float(x[0]),
            reverse=True
        )

        # Return best 10 to RAG
        return [r for _, r in ranked[:10]]

    except Exception as e:
        print("❌ Search failed:", e)
        return []



# ---------------- RAG REASONING LAYER ---------------- #
def rag_reason(query, results):
    if not results:
        return "No relevant email found."

    context = ""
    for r in results:
        context += f"""
Subject: {r['subject']}
Sender: {r['sender']}
Date: {r['date']}
Body:
{r['body']}
--------------------------
"""

    prompt = f"""
You are an AI Gmail assistant.
User searched: "{query}"

These are REAL Gmail emails (subject + body below).
Your job:
- Understand user intent
- Carefully read provided emails
- Pick ONLY the MOST relevant ones
- Rank by meaning relevance
- Prefer emails with clear useful info
- Avoid spam unless relevant
- DO NOT hallucinate

Respond STRICTLY in this format:

Top Relevant Emails:
1) Subject - Sender - Date
   Why relevant:
2) Subject - Sender - Date
   Why relevant:
3) Subject - Sender - Date
   Why relevant:

If nothing truly relevant:
Say: No relevant email found.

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
        return f"⚠️ RAG reasoning failed: {e}"



def normalize_query(q):
    return q.lower().strip()



# ---------------- MAIN ---------------- #
if __name__ == "__main__":
    print("🔍 AI Gmail Smart Search + RAG Ready!")

    while True:
        user_input = input("\nType your search query (or 'exit'): ")
        if user_input.lower() == "exit":
            break

        query = normalize_query(user_input)

        results = search_emails(query)

        if not results:
            print("⚠️ No emails found")
            continue

        print("\n🤖 AI Final RAG Answer:\n")
        print(rag_reason(query, results))