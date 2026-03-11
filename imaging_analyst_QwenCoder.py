import os
import json
import traceback
import re
from ollama import Client
from pypdf import PdfReader

# --- CONFIGURATION ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"

# INPUTS
ACCIDENT_DATE = "2023-07-05"
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_FILENAME = "IMAGING_ANALYSIS_EXPLAINED.txt"

# MODEL
# Updated to the new reasoning model (Feb 2026 Recommendation)
MODEL_NAME = "qwen3-coder-next:q4_k_m" 
CHUNK_SIZE = 10 
# ---------------------

def run_imaging_review():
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
        print("   -> Connected to AI.")
    except Exception as e:
        raise ConnectionError(f"Connection Failed: {e}")

    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"Missing file: {pdf_path}")
    
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Found {len(pages)} pages.")

    # 3. SCANNING
    imaging_reports = []
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    print(f"3. Scanning for MRI/CT/X-Ray Results ({len(chunk_list)} batches)...")

    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Batch {i+1}/{len(chunk_list)}: Hunting for scans...")

        # UPDATED PROMPT: Requesting Reasoning/Definition
        prompt = f"""
        You are a Neuroradiology Consultant.
        REVIEW text for DIAGNOSTIC IMAGING reports (MRI, CT, X-Ray, EMG).
        ACCIDENT DATE: {ACCIDENT_DATE}
        
        If no imaging reports found, return JSON: {{ "found": false }}
        
        If found, return JSON with "scans" list:
        - "date": Date of scan
        - "modality": Type/Body Part
        - "impression": Verbatim summary.
        - "mechanism": How a crash causes this.
        
        - "causality_breakdown": A LIST of objects for every major finding. 
             For each finding, you must provide:
             1. "finding_name": (e.g. "Edema", "Osteophytes")
             2. "category": (MUST be "ACUTE" or "CHRONIC")
             3. "evidence_quote": "Exact text from report proving this"
             4. "reasoning": Define the term in plain English and explain WHY you categorized it this way. (e.g. "Edema is fluid buildup caused by inflammation, indicating recent trauma.")
        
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
                    options={'temperature': 0.1, 'num_ctx': 14000}
                )
                
                content = response['message']['content']
                
                # --- DEEPSEEK CLEANING PATCH (ROBUST) ---
                # Removes the <think>...</think> block so we only get the JSON.
                # Uses Regex to handle newlines or messy formatting.
                if "<think>" in content:
                    content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
                # ----------------------------------------
                
                data = json.loads(content)
                
                if data.get("found") is False:
                    success = True
                    break
                
                scans = data.get("scans", [])
                if scans:
                    print(f"      [!] FOUND {len(scans)} REPORT(S)!")
                    imaging_reports.extend(scans)
                
                success = True
                break 
            except Exception as e:
                print(f"      [Retry {attempt+1}] Error: {e}")
        
        if not success: print(f"      [ERROR] Skipped Batch {i+1}.")

    # 4. GENERATE REPORT (New Format)
    print("4. Generating Final Analysis...")
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("DIAGNOSTIC IMAGING ANALYSIS (EXPLAINED)\n")
        f.write(f"Accident Date: {ACCIDENT_DATE}\n")
        f.write("====================================================\n\n")
        
        if not imaging_reports:
            f.write("No diagnostic imaging reports were identified.\n")
        
        for idx, scan in enumerate(imaging_reports):
            date = scan.get('date', 'Unknown Date')
            modality = scan.get('modality', 'Unknown Scan')
            
            f.write(f"SCAN #{idx+1}: {modality} ({date})\n")
            f.write("-" * 40 + "\n")
            
            # 1. IMPRESSION
            f.write(f"RADIOLOGIST'S IMPRESSION:\n{scan.get('impression', 'N/A')}\n\n")
            
            # 2. THE TRAUMA EVIDENCE (With Explanation)
            f.write("EVIDENCE OF ACUTE TRAUMA (Use for Demand):\n")
            breakdown = scan.get('causality_breakdown', [])
            has_acute = False
            for item in breakdown:
                if str(item.get('category')).upper() == "ACUTE":
                    has_acute = True
                    fname = item.get('finding_name', 'Finding')
                    quote = item.get('evidence_quote', 'N/A')
                    reason = item.get('reasoning', 'N/A')
                    
                    f.write(f"   [+] {fname}\n")
                    f.write(f"       Quote: \"{quote}\"\n")
                    f.write(f"       Analysis: {reason}\n\n")
            
            if not has_acute:
                f.write("   (No specific acute findings listed)\n\n")

            # 3. CHRONIC FINDINGS (With Explanation)
            f.write("PRE-EXISTING / CHRONIC FINDINGS (Anticipate Defense):\n")
            has_chronic = False
            for item in breakdown:
                if str(item.get('category')).upper() == "CHRONIC":
                    has_chronic = True
                    fname = item.get('finding_name', 'Finding')
                    quote = item.get('evidence_quote', 'N/A')
                    reason = item.get('reasoning', 'N/A')
                    
                    f.write(f"   [-] {fname}\n")
                    f.write(f"       Quote: \"{quote}\"\n")
                    f.write(f"       Analysis: {reason}\n\n")
            
            # 4. MECHANISM
            f.write(f"MECHANISM OF INJURY:\n{scan.get('mechanism', 'N/A')}\n")
            
            f.write("\n" + "="*50 + "\n\n")
            
    print(f"   -> Done! Report saved to: {OUTPUT_FILENAME}")

if __name__ == "__main__":
    try:
        run_imaging_review()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")