import os
import json
import csv
import time
import traceback
import re
from datetime import datetime
from ollama import Client
from pypdf import PdfReader
from pathlib import Path

# --- CONFIGURATION ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"
INPUT_FILENAME = "medical_record.pdf"

# OUTPUT FILES
FILE_LOGIC = "1_LIEN_ARGUMENT_LOG.csv"
FILE_SUMMARY = "2_DEFENSE_NARRATIVE.txt"

# --- THE MODEL ROSTER ---
MODEL_AUDIT = "deepseek-r1:32b"
MODEL_WRITER = "gemma3:27b" 

# SETTINGS
CHUNK_SIZE = 10
# ---------------------

def get_client():
    if AT_HOME: return Client(host='http://127.0.0.1:11434')
    else: return Client(host=HOME_IP_ADDRESS)

def clean_deepseek(content):
    if not content: return ""
    if "<think>" in content:
        content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
    if "```" in content:
        content = re.sub(r'```json', '', content, flags=re.IGNORECASE)
        content = re.sub(r'```', '', content)
    return content.strip()

def is_valid_text(text_chunk):
    if not text_chunk or len(text_chunk) < 50: return False, "Too short"
    letters = sum(c.isalpha() for c in text_chunk)
    ratio = letters / len(text_chunk)
    if ratio < 0.40: return False, "Low text density (Graph/Billing)"
    return True, "Valid"

def parse_date(date_str):
    if not date_str or date_str == "N/A": return datetime.max
    try: return datetime.strptime(date_str, "%Y-%m-%d")
    except:
        try: return datetime.strptime(date_str, "%m/%d/%Y")
        except: return datetime.max

def get_downloads_path():
    """Returns the path to the user's Downloads folder."""
    return str(Path.home() / "Downloads")

def get_user_inputs():
    print("\n--- LIEN DEFENSE ENGINE V2: CHRONOLOGICAL & CITED ---")
    
    # 1. Accident Date
    while True:
        acc_date = input("ENTER ACCIDENT DATE (YYYY-MM-DD): ").strip()
        try:
            datetime.strptime(acc_date, "%Y-%m-%d")
            break
        except ValueError:
            print("(!) Invalid format. Use YYYY-MM-DD")

    # 2. Cutoff Date
    while True:
        cutoff_date = input("ENTER CUTOFF DATE (Return to Baseline) (YYYY-MM-DD): ").strip()
        try:
            datetime.strptime(cutoff_date, "%Y-%m-%d")
            break
        except ValueError:
            print("(!) Invalid format. Use YYYY-MM-DD")
            
    return acc_date, cutoff_date

def run_lien_defense():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    
    # --- INTERACTIVE SETUP ---
    ACCIDENT_DATE_STR, TREATMENT_CUTOFF_STR = get_user_inputs()
    
    print("\n--- INITIALIZING AUDIT ---")
    client = get_client()

    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path): raise FileNotFoundError("PDF not found.")
    reader = PdfReader(pdf_path)
    # Extract text but keep it as a list of pages
    raw_pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Loaded {len(raw_pages)} pages.")
    
    chunk_list = list(range(0, len(raw_pages), CHUNK_SIZE))
    all_visits = [] # Master list for sorting
    
    # ==============================================================================
    # PHASE 1: THE MEDICAL AUDIT (Row-by-Row Defense)
    # ==============================================================================
    print(f"\n[PHASE 1] GENERATING AUDIT LOG (Model: {MODEL_AUDIT})")
    
    for i, start_index in enumerate(chunk_list):
        # We need to build the chunk text with explicit page markers
        chunk_pages = raw_pages[start_index : start_index + CHUNK_SIZE]
        
        chunk_text_with_pages = ""
        valid_char_count = 0
        
        for p_idx, p_text in enumerate(chunk_pages):
            actual_page_num = start_index + p_idx + 1
            chunk_text_with_pages += f"\n\n*** PDF PAGE {actual_page_num} ***\n{p_text}"
            valid_char_count += len(p_text)

        # Skip empty chunks
        if valid_char_count < 100: continue

        print(f"   -> Auditing Batch {i+1} (Pages {start_index+1}-{start_index+CHUNK_SIZE})...")
        
        prompt = f"""
        You are a Medical Bill Auditor for a Defense Firm.
        ACCIDENT DATE: {ACCIDENT_DATE_STR}
        CUTOFF DATE (RETURN TO BASELINE): {TREATMENT_CUTOFF_STR}
        
        The text below contains markers like "*** PDF PAGE 12 ***".
        
        TASK: Extract medical visits. For each visit:
        1. Identify the "page" number from the markers.
        2. Determine the "Defense Category":
           - "PRE-EXISTING": Date is before {ACCIDENT_DATE_STR}.
           - "ACUTE WINDOW": Date is between {ACCIDENT_DATE_STR} and {TREATMENT_CUTOFF_STR}.
           - "UNRELATED/MAINTENANCE": Date is AFTER {TREATMENT_CUTOFF_STR}.
        
        OUTPUT JSON: {{ "visits": [ {{ "date": "YYYY-MM-DD", "page": "12", "provider": "...", "category": "...", "reasoning": "..." }} ] }}
        
        For "reasoning", specifically quote text showing the condition is "chronic", "degenerative", "routine", or "unchanged".
        
        TEXT:
        {chunk_text_with_pages[:15000]}
        """
        
        try:
            response = client.chat(
                model=MODEL_AUDIT,
                messages=[{'role': 'user', 'content': prompt}],
                format='json',
                options={'temperature': 0.1, 'num_predict': 1500, 'num_ctx': 10000}
            )
            content = clean_deepseek(response['message']['content'])
            if content:
                data = json.loads(content)
                visits = data.get("visits", [])
                if isinstance(visits, dict): visits = [visits]
                
                if visits:
                    print(f"      -> Found {len(visits)} encounters.")
                    all_visits.extend(visits)
                    
        except Exception as e:
            print(f"      [Error] Batch {i+1}: {e}")

    # --- SORTING & SAVING CSV ---
    print("\n   -> Sorting Audit Log by Date...")
    all_visits.sort(key=lambda x: parse_date(x.get('date', 'N/A')))
    
    # Save to Downloads to avoid OneDrive locking
    csv_filename = f"LIEN_DEFENSE_LOG_{int(time.time())}.csv"
    csv_path = os.path.join(get_downloads_path(), csv_filename)
    
    try:
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Date", "Page", "Category", "Provider", "Defense Argument"])
            
            for v in all_visits:
                writer.writerow([
                    v.get('date', 'N/A'),
                    v.get('page', 'N/A'),
                    v.get('category', 'UNKNOWN').upper(),
                    v.get('provider', 'N/A'),
                    v.get('reasoning', 'N/A')
                ])
        print(f"   -> [SUCCESS] Saved Audit Log to Downloads: {csv_filename}")
    except Exception as e:
        print(f"   [!] CSV Save Failed: {e}")

    # ==============================================================================
    # PHASE 2: THE ARGUMENT LETTER
    # ==============================================================================
    print(f"\n[PHASE 2] DRAFTING ARGUMENT (Model: {MODEL_WRITER})")
    
    # We construct a text context from our sorted list
    audit_context = ""
    for v in all_visits:
        audit_context += f"Date: {v.get('date')} | Cat: {v.get('category')} | Note: {v.get('reasoning')}\n"
    
    prompt = f"""
    You are a Defense Attorney writing a letter to a Health Insurance Lien Holder.
    
    FACTS:
    - Accident: {ACCIDENT_DATE_STR}
    - Cutoff (MMI): {TREATMENT_CUTOFF_STR}
    
    DATA (CHRONOLOGICAL AUDIT):
    {audit_context[:20000]}
    
    TASK:
    Write a persuasive argument section summarizing why treatment AFTER {TREATMENT_CUTOFF_STR} is not related to the accident.
    1. Highlight the "PRE-EXISTING" entries to establish a baseline.
    2. Argue that "UNRELATED/MAINTENANCE" entries after the cutoff match that baseline.
    3. Use a firm, professional tone.
    """
    
    try:
        response = client.chat(
            model=MODEL_WRITER,
            messages=[{'role': 'user', 'content': prompt}],
            options={'num_ctx': 24000} 
        )
        
        summary_filename = "DEFENSE_ARGUMENT.txt"
        with open(os.path.join(script_dir, summary_filename), "w", encoding="utf-8") as f:
            f.write(response['message']['content'])
        
        print(f"   -> Argument saved to {summary_filename}")
        
    except Exception as e:
        print(f"   -> [Error] Narrative generation failed: {e}")

    print("\n--- DEFENSE ANALYSIS COMPLETE ---")

if __name__ == "__main__":
    try:
        run_lien_defense()
    except Exception as e:
        print(traceback.format_exc())
    input("Press ENTER to close...")