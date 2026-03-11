import pdfplumber
import requests
import json
import csv
import os
import sys
import time  # Added time for the retry pause
import fitz  # PyMuPDF
from tqdm import tqdm

# ==========================================
# CONFIGURATION
# ==========================================
HOME_IP = "100.88.52.108:11434"

if len(sys.argv) > 1:
    PDF_PATH = sys.argv[1]
else:
    print("--- NO FILE DETECTED ---")
    print("Please drag and drop a PDF file onto the .bat launcher.")
    input("Press Enter to exit...")
    sys.exit()

CSV_NAME_PREFIX = "Scan_Results"
HIGHLIGHT_SUFFIX = "_HIGHLIGHTED"

# <--- IMPORTANT: SET TO FALSE FOR THE REAL RUN
TEST_MODE = False  

MODEL_NAME = "qwen3-coder-next:q4_k_m"

# <--- CHANGED FROM 5 TO 3 (Better for dense records)
CHUNK_SIZE = 3 

# ==========================================
# THE AI PROMPT
# ==========================================
SYSTEM_PROMPT = """
You are a medical data extraction assistant. 
TASK: Review the provided text. Look ONLY for mentions of:
1. Low Back Pain
2. Neck Pain
3. Surgery (Any type)

OUTPUT FORMAT:
Return a strictly valid JSON list of objects.
Example:
[
    {
        "date": "2023-05-12", 
        "condition": "Low Back Pain", 
        "exact_quote": "patient complains of lbp"
    },
    {
        "date": "Unknown", 
        "condition": "Surgery", 
        "exact_quote": "post-surgical fusion"
    }
]

RULES:
- "exact_quote": You MUST include a short (3-10 words) snippet of text COPIED EXACTLY from the document.
- "date": Use YYYY-MM-DD.
- JSON ONLY.
"""

def query_home_gpu(text_chunk):
    url = f"http://{HOME_IP}/api/generate"
    payload = {
        "model": MODEL_NAME,
        "system": SYSTEM_PROMPT,
        "prompt": f"Analyze this medical record text:\n\n{text_chunk}",
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_ctx": 8192}
    }

    # RETRY LOOP (New Feature)
    max_retries = 3
    for attempt in range(max_retries):
        try:
            # <--- CHANGED TIMEOUT TO 600 SECONDS (10 Minutes)
            response = requests.post(url, json=payload, timeout=600)
            response.raise_for_status()
            response_json = response.json()
            if 'response' in response_json:
                return json.loads(response_json['response'])
            return []
            
        except requests.exceptions.ReadTimeout:
            tqdm.write(f"\n[WARNING] Timeout on attempt {attempt+1}. Retrying...")
            time.sleep(5) # Wait 5 seconds before trying again
        except Exception as e:
            tqdm.write(f"\n[ERROR] Connection failed: {e}")
            time.sleep(5)
    
    # If we fail 3 times, give up on this chunk
    tqdm.write("[FAIL] Skipping this chunk after 3 failed attempts.")
    return []

def main():
    stats = {"Low Back Pain": 0, "Neck Pain": 0, "Surgery": 0, "Other": 0}
    
    toc_surgery = []
    toc_neck = []
    toc_back = []
    toc_other = []

    try:
        print(f"--- STARTING SCAN (HEAVY DUTY EDITION) ---")
        
        if not os.path.exists(PDF_PATH):
            return

        base_name = os.path.basename(PDF_PATH).replace(".pdf", "")
        folder_path = os.path.dirname(PDF_PATH)
        
        csv_filename = os.path.join(folder_path, f"{CSV_NAME_PREFIX}_{base_name}.csv")
        highlight_filename = os.path.join(folder_path, f"{base_name}{HIGHLIGHT_SUFFIX}.pdf")
        
        print(f"Target: {base_name}")

        with open(csv_filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(["Page_Range", "Date", "Condition", "Quote", "Raw_Data"])

        with pdfplumber.open(PDF_PATH) as pdf:
            doc = fitz.open(PDF_PATH)
            
            total_pages = len(pdf.pages)
            if TEST_MODE:
                total_pages = 20
                print("!!! RUNNING IN TEST MODE !!!")

            for i in tqdm(range(0, total_pages, CHUNK_SIZE), desc="Scanning"):
                chunk_text = ""
                end_page = min(i + CHUNK_SIZE, total_pages)
                current_pages_label = f"Pg {i+1}-{end_page}"
                
                for p in range(i, end_page):
                    try:
                        page_text = pdf.pages[p].extract_text()
                        if page_text: chunk_text += page_text + "\n"
                    except: continue

                if len(chunk_text.strip()) > 50:
                    results = query_home_gpu(chunk_text)
                    
                    if results:
                        if isinstance(results, dict): results = [results]
                        
                        if isinstance(results, list):
                            with open(csv_filename, 'a', newline='', encoding='utf-8') as f:
                                writer = csv.writer(f)
                                
                                for item in results:
                                    if not isinstance(item, dict): continue
                                    
                                    date = item.get('date', 'Unknown')
                                    cond = item.get('condition', 'Unknown')
                                    quote = item.get('exact_quote', '')
                                    
                                    color = (1, 1, 0)
                                    cond_lower = cond.lower()
                                    
                                    # Categorize for TOC and Stats
                                    bookmark_entry = [2, f"{date}: {quote[:30]}...", i + 1] 
                                    
                                    if "surgery" in cond_lower: 
                                        stats["Surgery"] += 1
                                        color = (1, 0, 0)
                                        toc_surgery.append(bookmark_entry)
                                    elif "neck" in cond_lower: 
                                        stats["Neck Pain"] += 1
                                        color = (1, 1, 0)
                                        toc_neck.append(bookmark_entry)
                                    elif "back" in cond_lower: 
                                        stats["Low Back Pain"] += 1
                                        color = (0, 1, 1)
                                        toc_back.append(bookmark_entry)
                                    else: 
                                        stats["Other"] += 1
                                        toc_other.append(bookmark_entry)

                                    writer.writerow([current_pages_label, date, cond, quote, ""])

                                    if quote and len(quote) > 3:
                                        for p_idx in range(i, end_page):
                                            page_obj = doc[p_idx]
                                            quads = page_obj.search_for(quote)
                                            if quads:
                                                for quad in quads:
                                                    annot = page_obj.add_highlight_annot(quad)
                                                    annot.set_colors(stroke=color)
                                                    annot.update()

                if TEST_MODE and end_page >= 20: break
            
            # BUILD THE TABLE OF CONTENTS
            print("\nGenerating Bookmarks...")
            final_toc = []
            
            if toc_surgery:
                final_toc.append([1, f"Surgery Mentions ({len(toc_surgery)})", 1])
                final_toc.extend(toc_surgery)
                
            if toc_neck:
                final_toc.append([1, f"Neck Pain Mentions ({len(toc_neck)})", 1])
                final_toc.extend(toc_neck)
                
            if toc_back:
                final_toc.append([1, f"Low Back Pain Mentions ({len(toc_back)})", 1])
                final_toc.extend(toc_back)
                
            doc.set_toc(final_toc)
            
            print("Saving highlighted PDF...")
            doc.save(highlight_filename, garbage=4, deflate=True, clean=True)
            doc.close()

        print("\nDONE. Open the PDF and check the Bookmarks/Outline sidebar.")

    except Exception as e:
        print(f"\n[CRASH] The script crashed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
    print("\nDone.")
    input("Press Enter to close this window...")