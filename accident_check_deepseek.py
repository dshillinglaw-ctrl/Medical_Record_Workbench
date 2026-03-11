import os
import json
from ollama import Client 
import csv
import traceback 
from pypdf import PdfReader

# --- CONFIGURATION ---
AT_HOME = False  
HOME_IP_ADDRESS = "http://100.88.52.108:11434" 

# Model: qwen2.5:32b (Perfect balance of speed/intelligence)
MODEL_NAME = "deepseek-r1:32b" 
CHUNK_SIZE = 10 
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_FILENAME = "ACCIDENT_CAUSALITY_REPORT.csv" 
# ---------------------

def run_medical_review():
    # 0. DETERMINE PATHS (The Fix)
    # This forces Python to look in the folder where THIS script is saved
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    output_path = os.path.join(script_dir, OUTPUT_FILENAME)

    # SETUP CLIENT
    if AT_HOME:
        print("--- RUNNING IN LOCAL MODE (HOME) ---")
        client = Client(host='http://127.0.0.1:11434')
    else:
        print(f"--- RUNNING IN REMOTE MODE (OFFICE) ---")
        print(f"Targeting Home PC at: {HOME_IP_ADDRESS}")
        client = Client(host=HOME_IP_ADDRESS)

    # 1. TEST CONNECTION
    print("1. Testing connection...")
    try:
        client.list()
        print("   -> Success! Connected.")
    except Exception as e:
        raise ConnectionError(f"Could not connect to Home PC.\nError: {e}")

    # 2. READ PDF (Using the Absolute Path)
    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path):
        # List files in the directory to help debug
        found_files = os.listdir(script_dir)
        raise FileNotFoundError(f"Missing file!\nLooking for: {pdf_path}\nFound these instead: {found_files}")
    
    reader = PdfReader(pdf_path)
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        pages.append(text)
    
    print(f"   -> Found {len(pages)} pages.")

    # 3. PROCESS CHUNKS
    all_encounters = []
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    print(f"3. Starting Causality Review ({len(chunk_list)} batches)...")
    
    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Analyzing Batch {i+1}/{len(chunk_list)}...")
        
        # --- THE CAUSALITY PROMPT ---
        prompt = f"""
        You are a medical legal analyst reviewing records for a personal injury case.
        
        TASK:
        Extract every medical visit. For each visit, analyze if the treatment appears related to a MOTOR VEHICLE ACCIDENT (MVA).
        
        Look for clues like:
        - "MVA", "Car Crash", "Whiplash", "Trauma"
        - "Acute onset" vs "Chronic/Degenerative"
        - Dates consistent with a recent injury vs long-standing history.
        
        RETURN JSON with a list "encounters":
        - "date": YYYY-MM-DD
        - "location": Name of Facility or Provider
        - "diagnosis": Diagnosis codes or description
        - "causation_analysis": A brief sentence explaining your judgment. 
           (Examples: "LIKELY RELATED - Patient states pain began after rear-end collision." 
            or "UNRELATED - Routine checkup for diabetes." 
            or "UNCERTAIN - Note mentions neck pain but does not specify cause.")
        
        TEXT:
        {chunk_text}
        """
        
        # Retry loop 
        success = False
        for attempt in range(3):
            try:
                response = client.chat(
                    model=MODEL_NAME, 
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.6, 'num_ctx': 12000} # R1 likes slightly higher temp
                )
                
                raw_content = response['message']['content']
                
                # --- DEEPSEEK CLEANER ---
                # If the model included "thoughts", strip them out so only JSON remains
                if "</think>" in raw_content:
                    raw_content = raw_content.split("</think>")[-1]
                # ------------------------

                data = json.loads(raw_content)
                new_items = data.get("encounters", [])
                all_encounters.extend(new_items)
                success = True
                break 
            except Exception as e:
                print(f"      [!] Batch {i+1} Retry {attempt+1}: {e}")

    # 4. SAVE TO CSV (Using Absolute Path)
    print(f"4. Saving report to {OUTPUT_FILENAME}...")
    
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Date", "Location of Service", "Diagnosis", "Causality Analysis"])
        
        for e in all_encounters:
            date = e.get('date', 'N/A')
            loc = str(e.get('location', '')).replace("['", "").replace("']", "")
            diag = str(e.get('diagnosis', '')).replace("['", "").replace("']", "")
            cause = str(e.get('causation_analysis', '')).replace("['", "").replace("']", "")
            writer.writerow([date, loc, diag, cause])
            
    print(f"   -> Done! Saved to: {output_path}")

if __name__ == "__main__":
    try:
        run_medical_review()
    except Exception as e:
        print("\n" + "="*50)
        print("CRITICAL ERROR")
        print("="*50)
        print(traceback.format_exc())
        print("="*50)
    
    input("\nPress ENTER to close...")