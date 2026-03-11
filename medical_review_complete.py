import os
import json
import csv
import traceback
import re
from ollama import Client
from pypdf import PdfReader

# --- CONFIGURATION ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"

# INPUTS
ACCIDENT_DATE = "2025-08-06" # <--- ENTER ACCIDENT DATE HERE
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_CSV = "COMPLETE_CAUSALITY_REPORT.csv"
OUTPUT_TXT = "COMPLETE_EXECUTIVE_SUMMARY.txt"

# --- MODEL CONFIGURATION (THE "SWITCH-HITTER") ---
# 1. THE ACCOUNTANT (For CSV/Data Extraction)
#    Use 'gpt-oss:20b' or 'qwen3-coder:30b'
MODEL_JSON = "gpt-oss:20b" 

# 2. THE AUTHOR (For Narrative Summaries)
#    Use 'gemma3:27b' or 'qwen3:30b'
MODEL_WRITER = "gemma3:27b"

# SHARED SETTINGS
CHUNK_SIZE = 10 
# ---------------------

def run_complete_review():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    csv_path = os.path.join(script_dir, OUTPUT_CSV)
    txt_path = os.path.join(script_dir, OUTPUT_TXT)

    # 1. CONNECT
    if AT_HOME:
        print("--- RUNNING LOCAL ---")
        client = Client(host='http://127.0.0.1:11434')
    else:
        print(f"--- RUNNING REMOTE (Target: {HOME_IP_ADDRESS}) ---")
        client = Client(host=HOME_IP_ADDRESS)
    
    try:
        client.list()
        print("   -> Connected to AI.")
    except Exception as e:
        raise ConnectionError(f"Connection Failed: {e}")

    # 2. READ PDF
    print(f"2. Reading PDF...")
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"Missing file: {pdf_path}")
    
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Found {len(pages)} pages.")

    # 3. DUAL-PROCESS CHUNKS
    all_encounters = [] # For CSV
    chunk_summaries = [] # For Text Summary
    
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    print(f"3. Starting Dual-Model Review ({len(chunk_list)} batches)...")
    print(f"   [Accountant]: {MODEL_JSON}")
    print(f"   [Author]:     {MODEL_WRITER}")

    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Processing Batch {i+1}/{len(chunk_list)}...")

        # --- TASK A: CAUSALITY EXTRACTION (Using MODEL_JSON) ---
        prompt_causality = f"""
        You are a medical data specialist.
        ACCIDENT DATE: {ACCIDENT_DATE}
        
        TASK: Extract medical encounters.
        RULES:
        - IF DATE < {ACCIDENT_DATE}: Label as "PRE-EXISTING".
        - IF DATE >= {ACCIDENT_DATE}: Label as "POST-ACCIDENT" and analyze causality.
        
        RETURN JSON list "encounters":
        - "date": YYYY-MM-DD
        - "location": Facility Name
        - "diagnosis": Diagnosis
        - "causation_analysis": Your judgment (Related/Unrelated/Pre-existing).
        
        TEXT:
        {chunk_text}
        """
        
        success_json = False
        for attempt in range(3):
            try:
                response = client.chat(
                    model=MODEL_JSON, # <--- USES THE ACCOUNTANT
                    messages=[{'role': 'user', 'content': prompt_causality}],
                    format='json',
                    options={'temperature': 0.1, 'num_ctx': 12000}
                )
                
                content = response['message']['content']
                # Clean DeepSeek/Thinking tags just in case
                if "<think>" in content: content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
                
                data = json.loads(content)
                new_items = data.get("encounters", [])
                all_encounters.extend(new_items)
                success_json = True
                break 
            except Exception as e:
                print(f"      [CSV] Retry {attempt+1}: {e}")
        
        if not success_json: print(f"      [CSV ERROR] Skipped CSV data for Batch {i+1}.")

        # --- TASK B: SUMMARY GENERATION (Using MODEL_WRITER) ---
        prompt_summary = f"""
        You are a Senior Legal Nurse Consultant.
        You are reviewing a section of medical records (Pages {start_index+1}-{start_index+len(chunk)}).
        ACCIDENT DATE: {ACCIDENT_DATE}
        
        TASK: Summarize key medical facts for this section.
        Separate findings into:
        1. PRE-ACCIDENT HISTORY
        2. POST-ACCIDENT INJURIES/CARE
        
        Keep it concise but professional.
        
        TEXT:
        {chunk_text}
        """
        
        try:
            response = client.chat(
                model=MODEL_WRITER, # <--- USES THE AUTHOR
                messages=[{'role': 'user', 'content': prompt_summary}],
                options={'temperature': 0.2, 'num_ctx': 12000}
            )
            note = f"--- BATCH {i+1} NOTES ---\n{response['message']['content']}\n"
            chunk_summaries.append(note)
        except Exception as e:
            print(f"      [SUMMARY ERROR] Skipped Summary for Batch {i+1}: {e}")


    # 4. SAVE OUTPUTS
    print("4. Saving Outputs...")

    # SAVE CSV
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Date", "Location", "Diagnosis", "Causality Analysis"])
        for e in all_encounters:
            writer.writerow([
                e.get('date', 'N/A'),
                str(e.get('location', '')).replace("['", "").replace("']", ""),
                str(e.get('diagnosis', '')).replace("['", "").replace("']", ""),
                str(e.get('causation_analysis', '')).replace("['", "").replace("']", "")
            ])
    print(f"   -> Saved CSV: {OUTPUT_CSV}")

    # GENERATE & SAVE FINAL SUMMARY
    print("   -> Generating Final Executive Summary...")
    all_notes = "\n".join(chunk_summaries)
    
    final_prompt = f"""
    You are a Senior Legal Nurse Consultant.
    ACCIDENT DATE: {ACCIDENT_DATE}
    
    Based on these raw notes, write a narrative EXECUTIVE SUMMARY.
    The tone should be persuasive but fact-based, suitable for a demand letter.
    
    Structure:
    1. PRE-EXISTING HISTORY (Before {ACCIDENT_DATE})
    2. ACCIDENT & INITIAL INJURIES (On/Around {ACCIDENT_DATE})
    3. TREATMENT COURSE & CAUSALITY
    4. CURRENT STATUS
    
    RAW NOTES:
    {all_notes}
    """
    
    try:
        final_resp = client.chat(
            model=MODEL_WRITER, # <--- USES THE AUTHOR
            messages=[{'role': 'user', 'content': final_prompt}],
            options={'temperature': 0.2, 'num_ctx': 16000}
        )
        final_text = final_resp['message']['content']
        
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(f"MEDICAL SUMMARY (DOI: {ACCIDENT_DATE})\n")
            f.write("========================================\n\n")
            f.write(final_text)
        print(f"   -> Saved Summary: {OUTPUT_TXT}")
        
    except Exception as e:
        print(f"   [ERROR] Could not generate final summary: {e}")

if __name__ == "__main__":
    try:
        run_complete_review()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")