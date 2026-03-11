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
ACCIDENT_DATE = "2025-08-06"
INPUT_FILENAME = "medical_record.pdf"

# OUTPUT FILES
FILE_IMAGING = "1_IMAGING_DEEPSEEK.txt"
FILE_CSV     = "2_CAUSALITY_SPREADSHEET.csv"
FILE_SUMMARY = "3_EXECUTIVE_SUMMARY.txt"

# --- EXECUTION SWITCHES ---
RUN_PHASE_1_IMAGING = True  
RUN_PHASE_2_CSV     = True
RUN_PHASE_3_SUMMARY = True

# --- THE MODEL ROSTER ---
MODEL_IMAGING = "deepseek-r1:32b"
MODEL_CSV = "qwen3:32b"       
MODEL_SUMMARY = "gemma3:27b"

# SETTINGS
CHUNK_SIZE = 10
# ---------------------

def get_client():
    if AT_HOME:
        return Client(host='http://127.0.0.1:11434')
    else:
        return Client(host=HOME_IP_ADDRESS)

def clean_deepseek(content):
    """
    Removes <think> tags and markdown code blocks from responses
    to ensure clean JSON parsing.
    """
    # 1. Remove <think> blocks
    if "<think>" in content:
        content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
    
    # 2. Remove markdown code blocks (```json ... ```)
    if "```" in content:
        content = re.sub(r'```json', '', content, flags=re.IGNORECASE)
        content = re.sub(r'```', '', content)
    
    return content.strip()

def is_valid_text(text_chunk):
    """
    AUTO-GARBAGE DETECTOR:
    Checks if a chunk is likely a graph, table soup, or gibberish.
    Returns: (Boolean is_valid, String reason)
    """
    if not text_chunk or len(text_chunk) < 50:
        return False, "Too short/empty"
    
    # Count meaningful characters (Letters) vs Total
    letters = sum(c.isalpha() for c in text_chunk)
    total = len(text_chunk)
    if total == 0: return False, "Empty"
    ratio = letters / total
    
    # If less than 40% of the characters are letters, it's probably a graph/billing table
    if ratio < 0.40:
        return False, f"Low text density ({ratio:.2%}) - Likely a graph or billing code dump"
        
    return True, "Valid"

def run_mega_review():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    
    # 1. SETUP
    print("--- STARTING MEDICAL LEGAL ENGINE (AUTO-PILOT MODE) ---")
    client = get_client()
    try:
        client.list()
        print("   -> AI Connected.")
    except:
        raise ConnectionError("Could not connect to Ollama.")

    # 2. READ PDF
    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path): raise FileNotFoundError("PDF not found.")
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Loaded {len(pages)} pages.")
    
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    # ==============================================================================
    # PHASE 1: IMAGING ANALYSIS
    # ==============================================================================
    if RUN_PHASE_1_IMAGING:
        print(f"\n[PHASE 1/3] IMAGING ANALYSIS (Model: {MODEL_IMAGING})")
        imaging_reports = []
        trigger_words = ["MRI", "CT ", "X-RAY", "RADIOLOGY", "IMAGING", "ULTRASOUND", "IMPRESSION"]
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            
            # 1. OPTIMIZATION: Keyword Check
            if not any(word in chunk_text.upper() for word in trigger_words):
                continue
                
            # 2. SAFETY: Garbage Check
            valid, reason = is_valid_text(chunk_text)
            if not valid:
                print(f"   -> [AUTO-SKIP] Batch {i+1}: {reason}")
                continue

            print(f"   -> Analyzing Batch {i+1}...")
            
            prompt = f"""
            You are a Neuroradiologist. ACCIDENT DATE: {ACCIDENT_DATE}
            REVIEW text for IMAGING reports (MRI, CT, X-RAY).
            If none found, return JSON {{ "found": false }}
            If found, return JSON with "scans" list. 
            Each scan object must have keys: "modality", "date", "impression".
            TEXT:
            {chunk_text}
            """
            
            try:
                response = client.chat(
                    model=MODEL_IMAGING,
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.1, 'num_ctx': 14000}
                )
                content = clean_deepseek(response['message']['content'])
                data = json.loads(content)
                
                if data.get("scans"):
                    # Handle case where AI returns a single dict instead of a list
                    scans_found = data['scans']
                    if isinstance(scans_found, dict):
                        scans_found = [scans_found]
                        
                    print(f"      [!] Found {len(scans_found)} scan(s).")
                    imaging_reports.extend(scans_found)
                    
            except Exception as e:
                print(f"      [Error] Batch {i+1} failed: {e}")

        # SAVE IMAGING REPORT
        with open(os.path.join(script_dir, FILE_IMAGING), "w", encoding="utf-8") as f:
            f.write("IMAGING ANALYSIS (DEEPSEEK)\n===========================\n")
            
            for scan in imaging_reports:
                # ERROR FIX: Handle cases where 'scan' is just a string or missing keys
                if isinstance(scan, str):
                    f.write(f"\nSCAN: {scan}\n")
                    f.write("IMPRESSION: (AI returned raw text, see PDF)\n")
                elif isinstance(scan, dict):
                    modality = scan.get('modality', 'Unknown Modality')
                    date = scan.get('date', 'Unknown Date')
                    impression = scan.get('impression', 'No impression extracted.')
                    f.write(f"\nSCAN: {modality} ({date})\n")
                    f.write(f"IMPRESSION: {impression}\n")
                else:
                    f.write("\n[Unknown Data Format returned by AI]\n")

    else:
        print("\n[PHASE 1] Skipped (Switch is OFF).")

    # ==============================================================================
    # PHASE 2: CAUSALITY SPREADSHEET (AUTO-SAVE & AUTO-SKIP)
    # ==============================================================================
    if RUN_PHASE_2_CSV:
        print(f"\n[PHASE 2/3] DATA EXTRACTION (Model: {MODEL_CSV})")
        
        csv_path = os.path.join(script_dir, FILE_CSV)
        mode = "a" if os.path.exists(csv_path) else "w"
        
        with open(csv_path, mode, newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if mode == "w": writer.writerow(["Date", "Location", "Diagnosis", "Analysis"])
            
            for i, start_index in enumerate(chunk_list):
                chunk = pages[start_index : start_index + CHUNK_SIZE]
                chunk_text = "\n".join(chunk)
                
                valid, reason = is_valid_text(chunk_text)
                if not valid:
                    print(f"   -> [AUTO-SKIP] Batch {i+1}: {reason}")
                    continue

                print(f"   -> Extracting Batch {i+1}...")
                
                prompt = f"""
                ACCIDENT DATE: {ACCIDENT_DATE}
                Extract medical encounters to JSON "encounters".
                Each encounter must have: "date", "location", "diagnosis", "causation_analysis".
                TEXT:
                {chunk_text}
                """
                
                try:
                    response = client.chat(
                        model=MODEL_CSV,
                        messages=[{'role': 'user', 'content': prompt}],
                        format='json',
                        options={'temperature': 0.1, 'num_ctx': 12000}
                    )
                    content = clean_deepseek(response['message']['content'])
                    data = json.loads(content)
                    
                    batch_encounters = data.get("encounters", [])
                    if batch_encounters:
                        for e in batch_encounters:
                            # Safety check for dictionary format
                            if isinstance(e, dict):
                                writer.writerow([
                                    e.get('date', 'N/A'), 
                                    e.get('location', 'N/A'), 
                                    e.get('diagnosis', 'N/A'), 
                                    e.get('causation_analysis', 'N/A')
                                ])
                        f.flush() # Auto-save
                        print(f"      -> Saved {len(batch_encounters)} rows.")
                        
                except Exception as e:
                    print(f"      [Error] Batch {i+1} failed: {e}")
                    
    else:
         print("\n[PHASE 2] Skipped (Switch is OFF).")

    # ==============================================================================
    # PHASE 3: NARRATIVE SUMMARY
    # ==============================================================================
    if RUN_PHASE_3_SUMMARY:
        print(f"\n[PHASE 3/3] NARRATIVE GENERATION (Model: {MODEL_SUMMARY})")
        summary_path = os.path.join(script_dir, FILE_SUMMARY)
        
        # Use a list to hold summaries, but also append to file progressively if desired.
        # Here we just write at the end to keep it clean.
        final_summaries = []
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            
            valid, reason = is_valid_text(chunk_text)
            if not valid:
                 print(f"   -> [AUTO-SKIP] Batch {i+1}: {reason}")
                 continue

            print(f"   -> Summarizing Batch {i+1}...")
            
            prompt = f"Summarize the key medical events in this text. Keep it brief and chronological. TEXT: {chunk_text[:5000]}"
            
            try:
                response = client.chat(
                    model=MODEL_SUMMARY, 
                    messages=[{'role': 'user', 'content': prompt}],
                    options={'num_ctx': 8000}
                )
                # Clean any thought bubbles even for standard summary models just in case
                summary_text = clean_deepseek(response['message']['content'])
                final_summaries.append(f"--- BATCH {i+1} ---\n{summary_text}\n")
                
            except Exception as e:
                print(f"      [Error] Summary failed: {e}")

        # WRITE FINAL SUMMARY FILE
        with open(summary_path, "w", encoding="utf-8") as f:
            f.write(f"EXECUTIVE SUMMARY (Model: {MODEL_SUMMARY})\n")
            f.write(f"Generated on: {ACCIDENT_DATE} (Ref)\n")
            f.write("================================================\n\n")
            f.write("\n".join(final_summaries))
        print(f"   -> Saved summary to {FILE_SUMMARY}")

    print("\n--- ALL TASKS COMPLETE ---")

if __name__ == "__main__":
    try:
        run_mega_review()
    except Exception as e:
        print(traceback.format_exc())
    input("Press ENTER to close...")