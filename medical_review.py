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
ACCIDENT_DATE = "2023-06-15" # <--- ENTER ACCIDENT DATE HERE
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_FILENAME = "MASTER_CHRONOLOGY_V2.csv"

# MODEL
MODEL_NAME = "qwen2.5:32b" # Or "qwen2.5:14b" for speed
CHUNK_SIZE = 10 
# ---------------------

def run_medical_review():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    output_path = os.path.join(script_dir, OUTPUT_FILENAME)

    if AT_HOME:
        print("--- RUNNING LOCAL ---")
        client = Client(host='http://127.0.0.1:11434')
    else:
        print(f"--- RUNNING REMOTE (Target: {HOME_IP_ADDRESS}) ---")
        client = Client(host=HOME_IP_ADDRESS)

    try:
        client.list()
        print("   -> Connected.")
    except Exception as e:
        raise ConnectionError(f"Connection Failed: {e}")

    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"Missing file: {pdf_path}")
    
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Found {len(pages)} pages.")

    # PROCESS CHUNKS
    all_encounters = []
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    print(f"3. Starting Chronology Extraction ({len(chunk_list)} batches)...")
    
    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Processing Batch {i+1}/{len(chunk_list)}...")
        
        prompt = f"""
        You are a medical data extraction engine.
        ACCIDENT DATE: {ACCIDENT_DATE}
        
        EXTRACT every medical encounter as JSON.
        Fields: 
        - date (YYYY-MM-DD)
        - provider
        - diagnosis
        - treatment
        - timing (Value must be "PRE-ACCIDENT" if date is before {ACCIDENT_DATE}, otherwise "POST-ACCIDENT")
        
        TEXT:
        {chunk_text}
        """
        
        success = False
        for attempt in range(3):
            try:
                response = client.chat(
                    model=MODEL_NAME, 
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.1, 'num_ctx': 12000}
                )
                
                # Simple cleanup just in case
                content = response['message']['content']
                if "</think>" in content:
                    content = content.split("</think>")[-1]

                data = json.loads(content)
                new_items = data.get("encounters", [])
                all_encounters.extend(new_items)
                success = True
                break 
            except Exception as e:
                print(f"      [!] Batch {i+1} Retry {attempt+1}: {e}")
        
        if not success:
            print(f"      [ERROR] Skipped Batch {i+1}.")

    # 4. SAVE TO CSV
    print(f"4. Saving {len(all_encounters)} entries...")
    
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        # Added 'Timing' column header
        writer.writerow(["Date", "Provider", "Diagnosis", "Treatment", "Timing"])
        
        for e in all_encounters:
            date = e.get('date', 'N/A')
            prov = str(e.get('provider', '')).replace("['", "").replace("']", "")
            diag = str(e.get('diagnosis', '')).replace("['", "").replace("']", "")
            treat = str(e.get('treatment', '')).replace("['", "").replace("']", "")
            time_flag = str(e.get('timing', '')) # The new flag
            
            writer.writerow([date, prov, diag, treat, time_flag])
            
    print(f"   -> Done! Saved to {OUTPUT_FILENAME}")

if __name__ == "__main__":
    try:
        run_medical_review()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")