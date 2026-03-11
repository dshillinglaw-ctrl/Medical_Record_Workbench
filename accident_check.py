import os
import json
from ollama import Client 
import csv
import traceback 
from pypdf import PdfReader

# --- CONFIGURATION ---
AT_HOME = False  
HOME_IP_ADDRESS = "http://100.88.52.108:11434" 

# INPUTS
ACCIDENT_DATE = "2023-06-15" # <--- ENTER THE CRASH DATE HERE (YYYY-MM-DD)
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_FILENAME = "ACCIDENT_CAUSALITY_REPORT.csv" 

# MODEL SETTINGS
MODEL_NAME = "deepseek-r1:32b" # Using the Reasoning Model
CHUNK_SIZE = 10 
# ---------------------

def run_medical_review():
    # 0. PATH SETUP
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    output_path = os.path.join(script_dir, OUTPUT_FILENAME)

    # 1. CONNECT
    if AT_HOME:
        print("--- RUNNING LOCAL (HOME) ---")
        client = Client(host='http://127.0.0.1:11434')
    else:
        print(f"--- RUNNING REMOTE (Target: {HOME_IP_ADDRESS}) ---")
        client = Client(host=HOME_IP_ADDRESS)

    # Test Connection
    try:
        client.list()
        print("   -> Connected to AI.")
    except Exception as e:
        raise ConnectionError(f"Connection Failed: {e}")

    # 2. READ PDF
    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"Missing file: {pdf_path}")
    
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Found {len(pages)} pages.")

    # 3. PROCESS CHUNKS
    all_encounters = []
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    print(f"3. Starting Analysis with Accident Date: {ACCIDENT_DATE}...")
    
    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Analyzing Batch {i+1}/{len(chunk_list)}...")
        
        # --- THE PROMPT WITH DATE LOGIC ---
        prompt = f"""
        You are a medical legal analyst reviewing records for a personal injury case.
        
        CRITICAL FACT:
        The Motor Vehicle Accident (MVA) occurred on: {ACCIDENT_DATE}
        
        TASK:
        Extract every medical encounter. 
        For each encounter, compare the Date of Service to the Accident Date ({ACCIDENT_DATE}).
        
        RULES FOR CAUSALITY:
        1. IF DATE IS BEFORE {ACCIDENT_DATE}: Label as "PRE-EXISTING HISTORY".
        2. IF DATE IS ON/AFTER {ACCIDENT_DATE}: Analyze if the treatment is related to the crash (look for "MVA", "Trauma", "Whiplash").
        
        RETURN JSON with a list "encounters":
        - "date": YYYY-MM-DD
        - "location": Facility/Provider Name
        - "diagnosis": Diagnosis codes/description
        - "causation_analysis": Your judgment. 
           (Examples: 
            "PRE-EXISTING - Visit occurred 2 years prior to crash."
            "LIKELY RELATED - Patient presented to ER 2 days post-accident." 
            "UNRELATED - Routine checkup for diabetes post-accident.")
        
        TEXT:
        {chunk_text}
        """
        
        # Retry Loop with DeepSeek Cleaning
        success = False
        for attempt in range(3):
            try:
                response = client.chat(
                    model=MODEL_NAME, 
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.6, 'num_ctx': 12000}
                )
                
                raw_content = response['message']['content']
                
                # CLEANER: Remove <think> tags if they exist
                if "</think>" in raw_content:
                    raw_content = raw_content.split("</think>")[-1]
                
                data = json.loads(raw_content)
                new_items = data.get("encounters", [])
                all_encounters.extend(new_items)
                success = True
                break 
            except Exception as e:
                print(f"      [!] Batch {i+1} Retry {attempt+1}: {e}")
        
        if not success:
            print(f"      [ERROR] Skipped Batch {i+1}.")

    # 4. SAVE TO CSV
    print(f"4. Saving report to {OUTPUT_FILENAME}...")
    
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Date", "Location", "Diagnosis", "Causality Analysis"])
        
        for e in all_encounters:
            date = e.get('date', 'N/A')
            loc = str(e.get('location', '')).replace("['", "").replace("']", "")
            diag = str(e.get('diagnosis', '')).replace("['", "").replace("']", "")
            cause = str(e.get('causation_analysis', '')).replace("['", "").replace("']", "")
            
            writer.writerow([date, loc, diag, cause])
            
    print(f"   -> Done!")

if __name__ == "__main__":
    try:
        run_medical_review()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")