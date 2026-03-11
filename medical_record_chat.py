import requests
import json
import sys
import os
import textwrap

# ==========================================
# CONFIGURATION
# ==========================================
HOME_IP = "100.88.52.108:11434"
MODEL_NAME = "qwen3:32b"

# How many characters of the report to include in context.
# Qwen3:32b handles ~12,000 tokens. A typical summary report
# is 3,000-8,000 words, so this limit should rarely be hit.
MAX_REPORT_CHARS = 28000

# ==========================================
# SYSTEM PROMPT
# The model is told it is a legal/medical
# analyst with the full report as its knowledge base.
# ==========================================
def build_system_prompt(report_text):
    return f"""You are a medical and legal analyst assisting a personal injury attorney in Wisconsin.

You have been given a structured summary of a client's medical records, extracted from 272 pages of treatment notes spanning from before and after a motor vehicle accident that occurred on November 11, 2024. The accident was a rear-end collision.

Your job is to answer the attorney's questions about these records. You should:
- Draw conclusions from the data in the report, citing specific dates and quotes where relevant
- Flag any clinically significant patterns (e.g., worsening pain scores, new anatomical locations, new diagnoses)
- Identify objective findings (e.g., imaging results, physical exam findings like reduced ROM, positive orthopedic tests) that corroborate subjective pain complaints
- Note any medically recognized connections between rear-end collision mechanics and the documented injuries
- Flag gaps, inconsistencies, or anything that could be challenged by a defense IME physician
- Be direct and practical — this attorney needs analysis he can use in litigation

When you don't know something or the records don't address it, say so clearly.

====== MEDICAL RECORD SUMMARY REPORT ======
{report_text}
====== END OF REPORT ======
"""

def query_model(system_prompt, conversation_history):
    url = f"http://{HOME_IP}/api/chat"

    messages = [{"role": "system", "content": system_prompt}] + conversation_history

    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": True,
        "options": {
            "temperature": 0.2,
            "num_ctx": 14000,
            "num_predict": 2048,
        }
    }

    try:
        response = requests.post(url, json=payload, stream=True, timeout=300)
        response.raise_for_status()

        full_response = ""
        print("\nAnalyst: ", end="", flush=True)

        for line in response.iter_lines():
            if line:
                try:
                    chunk = json.loads(line.decode("utf-8"))
                    token = chunk.get("message", {}).get("content", "")
                    if token:
                        # Strip Qwen3 thinking tokens from stream
                        full_response += token
                        # Only print once we're past any <think> block
                        if "</think>" in full_response:
                            idx = full_response.index("</think>") + len("</think>")
                            visible = full_response[idx:]
                            # Print only newly added tokens after think block
                            if len(visible) > 0:
                                new_token = visible[-len(token):]
                                print(new_token, end="", flush=True)
                        elif "<think>" not in full_response:
                            print(token, end="", flush=True)

                    if chunk.get("done"):
                        break
                except json.JSONDecodeError:
                    continue

        print("\n")

        # Clean the response before storing in history
        import re
        clean = re.sub(r"<think>.*?</think>", "", full_response, flags=re.DOTALL).strip()
        return clean

    except requests.exceptions.ReadTimeout:
        print("\n[ERROR] Request timed out. The model may be busy. Try again.")
        return None
    except Exception as e:
        print(f"\n[ERROR] {e}")
        return None


def load_report(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
        if len(content) > MAX_REPORT_CHARS:
            print(f"\n[NOTE] Report is long ({len(content):,} chars). Truncating to first {MAX_REPORT_CHARS:,} characters to fit model context.")
            content = content[:MAX_REPORT_CHARS]
        return content
    except Exception as e:
        print(f"[ERROR] Could not read file: {e}")
        return None


def print_header(report_path):
    width = 60
    print("=" * width)
    print("  MEDICAL RECORD ANALYST — INTERACTIVE SESSION")
    print(f"  Model  : {MODEL_NAME}")
    print(f"  Report : {os.path.basename(report_path)}")
    print("=" * width)
    print()
    print("  Ask any question about the records.")
    print("  Type 'quit' or 'exit' to end the session.")
    print("  Type 'clear' to start a fresh conversation.")
    print("  Type 'save' to save the conversation to a text file.")
    print()
    print("-" * width)
    print()


def save_conversation(conversation_history, report_path):
    folder = os.path.dirname(report_path)
    base = os.path.basename(report_path).replace(".txt", "")
    timestamp = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M")
    save_path = os.path.join(folder, f"{base}_Chat_{timestamp}.txt")

    with open(save_path, 'w', encoding='utf-8') as f:
        f.write(f"Medical Record Analyst — Session saved {timestamp}\n")
        f.write(f"Report: {os.path.basename(report_path)}\n")
        f.write("=" * 60 + "\n\n")
        for msg in conversation_history:
            role = "ATTORNEY" if msg["role"] == "user" else "ANALYST"
            f.write(f"{role}:\n{msg['content']}\n\n")
            f.write("-" * 40 + "\n\n")

    print(f"  [Conversation saved to {os.path.basename(save_path)}]\n")


def main():
    if len(sys.argv) < 2:
        print("--- NO FILE DETECTED ---")
        print("Please drag and drop a summary report .txt file onto the .bat launcher.")
        input("Press Enter to exit...")
        sys.exit()

    report_path = sys.argv[1]

    if not os.path.exists(report_path):
        print(f"[ERROR] File not found: {report_path}")
        input("Press Enter to exit...")
        sys.exit()

    report_text = load_report(report_path)
    if not report_text:
        input("Press Enter to exit...")
        sys.exit()

    system_prompt = build_system_prompt(report_text)
    conversation_history = []

    print_header(report_path)

    # Offer a suggested opening question to get started
    print("  Suggested opening questions:")
    print("  - Is the new neck/upper back pain consistent with a rear-end collision?")
    print("  - What objective findings support the client's pain complaints?")
    print("  - How did the client's pain levels change after the accident?")
    print("  - Are there any gaps in treatment that a defense attorney might exploit?")
    print()

    while True:
        try:
            user_input = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n\nEnding session.")
            break

        if not user_input:
            continue

        if user_input.lower() in ("quit", "exit"):
            print("Ending session.")
            break

        if user_input.lower() == "clear":
            conversation_history = []
            print("\n  [Conversation cleared. Starting fresh.]\n")
            continue

        if user_input.lower() == "save":
            if conversation_history:
                save_conversation(conversation_history, report_path)
            else:
                print("  [Nothing to save yet.]\n")
            continue

        conversation_history.append({"role": "user", "content": user_input})

        response = query_model(system_prompt, conversation_history)

        if response:
            conversation_history.append({"role": "assistant", "content": response})
        else:
            # Remove the failed user message so conversation stays clean
            conversation_history.pop()


if __name__ == "__main__":
    main()
    print("Session ended.")
    input("Press Enter to close this window...")