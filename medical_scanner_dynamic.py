import pdfplumber
import requests
import json
import csv
import os
import sys
import time
import re
import fitz # PyMuPDF
from tqdm import tqdm

# ==========================================
# CONFIGURATION
# ==========================================
HOME_IP = "100.88.52.108:11434"
MODEL_NAME = "qwen3-coder-next:q4_k_m"

# Default gatekeeper keywords (We will append user's words to this)
BASE_KEYWORDS = ["pain", "surg", "fracture", "tear", "hernia", "bulge", "spasm"]

if len(sys.argv) > 1:
    PDF_PATH = sys.argv[1]
else:
    print("--- NO FILE DETECTED ---")
    print("Please drag and drop a PDF file onto the .bat launcher.")
    input("Press Enter to exit...")
    sys.exit()

CSV_NAME_PREFIX = "Dynamic_Scan"
HIGHLIGHT_SUFFIX = "_HIGHLIGHTED"

# ==========================================
# 1. GET USER INPUT
# ==========================================
print("\n" + "="*40)
print("   MEDICAL RECORD SCANNER - CUSTOM MODE")
print("="*40)
print("What specific injuries/body parts are you looking for?")
print("(Example: 'Left Knee, ACL Tear' or 'Headaches, TBI, Concussion')")
USER_TARGETS = input("\n> ENTER TARGETS: ").strip()

if not USER_TARGETS:
    print("No targets entered. Exiting.")
    sys.exit()

# ==========================================
# 2. DYNAMIC PROMPT GENERATION
# ==========================================
SYSTEM_PROMPT = f"""
You are a strict Medical Auditor for a Personal Injury law firm.
Review the provided medical text.

TARGETS (Look ONLY for these):
{USER_TARGETS}
- Also include any SURGERY or INJECTIONS related to these areas.

NEGATIVE CONSTRAINTS (Ignore these):
- DO NOT flag "Normal" findings (e.g., "Range of motion full", "No tenderness").
- DO NOT flag pain in body parts NOT listed above.
- DO NOT flag headers or templates (e.g., "Pain Assessment Tool").
- DO NOT flag lab values.

OUTPUT FORMAT:
Return a strictly valid JSON list. If the text contains ONLY normal findings or irrelevant body parts, return an empty list [].

JSON Structure:
[
    {{
        "date": "YYYY-MM-DD", 
        "category": "Relevant Injury",
        "finding": "Short summary (e.g., 'ACL Tear confirmed')",
        "quote": "Exact substring from text proving the finding",
        "reasoning": "Why this matches the user's request '{USER_TARGETS}'"
    }}
]
"""

# ==========================================
# 3. DYNAMIC GATEKEEPER
# ==========================================
# We take the user's input, split it into words, and add them to our "search list"
# This ensures Python only wakes up the AI if it sees "knee" or "acl" (if that's what you asked for).
user_words = re.findall(r'\w+', USER_TARGETS.lower())
# Remove common stopwords to avoid matching everything
stopwords = {'and', 'or', 'the', 'a', 'in', 'of', 'with', 'to', 'left', 'right', 'bilateral'}
filtered_words = [w for w in user_words if w not in stopwords and len(w) > 2]

DYNAMIC_KEYWORDS = BASE_KEYWORDS + filtered_words
print(f"\nScanning for keywords: {DYNAMIC_KEYWORDS}")
print("-" * 40)

def contains_keywords(text):
    """The Gatekeeper: Returns True only if relevant words exist."""
    text_lower = text.lower()
    for word in DYNAMIC_KEYWORDS:
        if word in text_lower:
            return True
    return False

def query_home_gpu(text_chunk):
    url = f"http://{HOME_IP}/api/generate"
    payload = {
        "model": MODEL_NAME,
        "system": SYSTEM_PROMPT,
        "prompt": f"Analyze this text for findings related to: {USER_TARGETS}\n\n{text_chunk}",
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.0, "num_ctx": 4096}
    }

    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = requests.post(url, json=payload, timeout=600)
            response.raise_for_status()
            response_json = response.json()
            if 'response' in response_json:
                clean_response = response_json['response'].replace("```json", "").replace("```", "")
                return json.loads(clean_response)
            return []
            
        except requests.exceptions.ReadTimeout:
            tqdm.write(f"\n[TIMEOUT] Retrying attempt {attempt+1}...")
            time.sleep(2)
        except Exception as e:
            tqdm.write(f"\n[ERROR] {e}")
            time.sleep(2)
    
    return []

def main():
    try:
        if not os.path.exists(PDF_PATH):
            return

        base_name = os.path.basename(PDF_PATH).replace(".pdf", "")
        folder_path = os.path.dirname(PDF_PATH)
        
        # Filename now includes the target (e.g., "Scan_Results_Smith_Knee.csv")
        safe_target_name = re.sub(r'\W+', '_', USER_TARGETS)[:15]
        csv_filename = os.path.join(folder_path, f"{CSV_NAME_PREFIX}_{base_name}_{safe_target_name}.csv")
        highlight_filename = os.path.join(folder_path, f"{base_name}_{safe_target_name}{HIGHLIGHT_SUFFIX}.pdf")
        
        with open(csv_filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(["Page", "Date", "Category", "Finding", "Quote", "AI Reasoning"])

        with pdfplumber.open(PDF_PATH) as pdf:
            doc = fitz.open(PDF_PATH)
            total_pages = len(pdf.pages)
            
            for i in tqdm(range(total_pages), desc=f"Scanning for {USER_TARGETS}"):
                try:
                    page_text = pdf.pages[i].extract_text()
                    if not page_text: continue
                    
                    if not contains_keywords(page_text):
                        continue 
                        
                    results = query_home_gpu(page_text)
                    
                    if results and isinstance(results, list):
                        with open(csv_filename, 'a', newline='', encoding='utf-8') as f:
                            writer = csv.writer(f)
                            
                            for item in results:
                                if not isinstance(item, dict): continue
                                
                                date = item.get('date', 'Unknown')
                                cat = item.get('category', 'Unknown')
                                finding = item.get('finding', 'Unknown')
                                quote = item.get('quote', '')
                                reason = item.get('reasoning', '')
                                
                                writer.writerow([i + 1, date, cat, finding, quote, reason])

                                if quote and len(quote) > 5:
                                    page_obj = doc[i]
                                    quads = page_obj.search_for(quote)
                                    if quads:
                                        # Use standard Yellow for all custom hits
                                        for quad in quads:
                                            annot = page_obj.add_highlight_annot(quad)
                                            annot.set_colors(stroke=(1, 1, 0))
                                            annot.update()

                except Exception as inner_e:
                    tqdm.write(f"[Page {i+1} Error] {inner_e}")

            print("Saving Highlighted PDF...")
            doc.save(highlight_filename)
            print(f"\nDONE. Results saved to: {csv_filename}")

    except Exception as e:
        print(f"\n[CRASH] {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
    input("Press Enter to close...")