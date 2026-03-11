import os
import time
from ollama import Client 
from pypdf import PdfReader
import traceback

# --- CONFIGURATION ---
AT_HOME = False 
HOME_IP_ADDRESS = "http://100.88.52.108:11434"

# INPUTS
ACCIDENT_DATE = "2025-05-25" # <--- ENTER ACCIDENT DATE HERE
INPUT_FILENAME = "medical_record.pdf"
OUTPUT_FILENAME = "EXECUTIVE_SUMMARY_V2.txt"

# MODEL
MODEL_NAME = "qwen2.5:32b" # Best "Writer" model
CHUNK_SIZE = 10 
# ---------------------

def run_summary_generator():
    # 0. PATH SETUP
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    output_path = os.path.join(script_dir, OUTPUT_FILENAME)

    # 1. CONNECT
    if AT_HOME:
        print("--- RUNNING LOCAL ---")
        client = Client(host='http://127.0.0.1:11434')
    else:
        print(f"--- RUNNING REMOTE (Target: {HOME_IP_ADDRESS}) ---")
        client = Client(host=HOME_IP_ADDRESS)
    
    # Test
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

    # 3. PHASE 1: THE MAP (Chunk Summaries)
    chunk_summaries = []
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    print(f"3. Phase 1: Analyzing {len(chunk_list)} sections...")

    for i, start_index in enumerate(chunk_list):
        chunk = pages[start_index : start_index + CHUNK_SIZE]
        chunk_text = "\n".join(chunk)
        
        print(f"   -> Analyzing Section {i+1}/{len(chunk_list)}...")
        
        # PROMPT UPDATED WITH DATE LOGIC
        prompt = f"""
        You are reviewing a section of medical records (Pages {start_index+1}-{start_index+len(chunk)}).
        CRITICAL DATE: The Accident occurred on {ACCIDENT_DATE}.
        
        TASK:
        Summarize the key medical facts. 
        explicitly categorize findings as:
        A. PRE-ACCIDENT HISTORY (Dates before {ACCIDENT_DATE})
        B. POST-ACCIDENT INJURIES/CARE (Dates on/after {ACCIDENT_DATE})
        
        Focus on physical injuries and treatments.
        
        TEXT:
        {chunk_text}
        """
        
        try:
            response = client.chat(
                model=MODEL_NAME, 
                messages=[{'role': 'user', 'content': prompt}],
                options={'temperature': 0.1, 'num_ctx': 12000}
            )
            note = f"--- NOTES FROM SECTION {i+1} ---\n{response['message']['content']}\n"
            chunk_summaries.append(note)
            
        except Exception as e:
            print(f"      [!] Error on Section {i+1}: {e}")

    # 4. PHASE 2: THE REDUCE (Final Narrative)
    print("4. Phase 2: Generating Final Executive Summary...")
    
    all_notes = "\n".join(chunk_summaries)
    
    # FINAL WRITER PROMPT UPDATED
    final_prompt = f"""
    You are a Senior Legal Nurse Consultant writing a case summary for an attorney.
    ACCIDENT DATE: {ACCIDENT_DATE}
    
    Below are the raw notes from a review of the client's medical records.
    
    TASK:
    Write a cohesive, narrative EXECUTIVE SUMMARY (approx. 500-1000 words).
    
    REQUIRED STRUCTURE:
    1. PRE-EXISTING MEDICAL HISTORY: Summarize any relevant issues dated BEFORE {ACCIDENT_DATE}. (If none, state "No significant history noted.")
    2. THE ACCIDENT & INITIAL INJURIES: What happened on/around {ACCIDENT_DATE}?
    3. TREATMENT COURSE: Summarize the care timeline chronologically.
    4. CURRENT STATUS: Is treatment ongoing?
    
    TONE: Professional, objective, and clear.
    
    RAW NOTES:
    {all_notes}
    """
    
    print("   -> Writing final report...")
    
    final_response = client.chat(
        model=MODEL_NAME, 
        messages=[{'role': 'user', 'content': final_prompt}],
        options={'temperature': 0.2, 'num_ctx': 16000} 
    )
    
    final_text = final_response['message']['content']

    # 5. SAVE
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(f"MEDICAL RECORD EXECUTIVE SUMMARY (DOI: {ACCIDENT_DATE})\n")
        f.write("====================================================\n\n")
        f.write(final_text)
        
    print(f"   -> Done! Report saved to: {OUTPUT_FILENAME}")

if __name__ == "__main__":
    try:
        run_summary_generator()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")