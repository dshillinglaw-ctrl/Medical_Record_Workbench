import os
import sys
import time
from ollama import Client 
from pypdf import PdfReader
import traceback

# ==========================================
# CONFIGURATION
# ==========================================

# 1. NETWORK SETUP
HOME_IP = "100.88.52.108"

# 2. THE SPECIALIST TEAM
SCRIBE_MODEL = "qwen3-coder-next:q4_k_m" 
WRITER_MODEL = "Llama3.3:latest"

# 3. TUNING
CONTEXT_SIZE = 32000
CHUNK_SIZE = 6

# ==========================================
# MAIN LOGIC
# ==========================================

def run_detailed_generator(pdf_path):
    print(f"\n--- DETAILED MEDICAL NARRATIVE GENERATOR ---")
    print(f"Target File: {os.path.basename(pdf_path)}")
    print(f"Scribe: {SCRIBE_MODEL} | Writer: {WRITER_MODEL}")
    
    # 1. CONNECT TO KING95
    print(f"\n[1/4] Connecting to King95 at {HOME_IP}...")
    try:
        client = Client(host=f"http://{HOME_IP}:11434")
        client.list()
        print("      -> Connection Established.")
    except Exception as e:
        print(f"\n[ERROR] Could not connect to King95.")
        print(f"Details: {e}")
        input("Press Enter to exit...")
        sys.exit()

    # 2. READ PDF
    print("\n[2/4] Reading PDF...")
    try:
        reader = PdfReader(pdf_path)
        pages = []
        for p in reader.pages:
            text = p.extract_text()
            if text:
                pages.append(text)
            else:
                pages.append("[IMAGE/BLANK PAGE]")
        total_pages = len(pages)
        print(f"      -> Successfully read {total_pages} pages.")
    except Exception as e:
        print(f"[ERROR] Could not read PDF: {e}")
        return

    # 3. PHASE 1: DATA EXTRACTION (THE SCRIBE)
    extracted_notes = []
    chunk_list = list(range(0, total_pages, CHUNK_SIZE))
    
    print(f"\n[3/4] Phase 1: Extracting Clinical Data ({len(chunk_list)} Batches)...")

    for i, start_index in enumerate(chunk_list):
        end_index = min(start_index + CHUNK_SIZE, total_pages)
        chunk = pages[start_index : end_index]
        chunk_text = "\n".join(chunk)
        
        print(f"      -> Batch {i+1}/{len(chunk_list)} (Pages {start_index+1}-{end_index})...")
        
        scribe_prompt = f"""
        You are a Medical Scribe. 
        TASK: Read the text below and EXTRACT every distinct clinical encounter.
        DO NOT SUMMARIZE. LIST THE FACTS.
        
        Format for each encounter found:
        - DATE: [YYYY-MM-DD]
        - PROVIDER: [Doctor/Facility Name]
        - COMPLAINT: [Direct quotes of pain/symptoms]
        - OBJECTIVE: [List specific measurements, ROM degrees, MRI findings, Vitals]
        - DIAGNOSIS/PLAN: [What was decided?]
        
        If a page contains no medical info, write "NO CLINICAL DATA".
        
        TEXT TO PROCESS:
        {chunk_text}
        """
        
        try:
            response = client.chat(
                model=SCRIBE_MODEL, 
                messages=[{'role': 'user', 'content': scribe_prompt}],
                options={'temperature': 0.1, 'num_ctx': CONTEXT_SIZE}
            )
            note = f"\n--- BATCH {i+1} DATA (Pages {start_index+1}-{end_index}) ---\n{response['message']['content']}\n"
            extracted_notes.append(note)
            
        except Exception as e:
            print(f"         [!] Error on Batch {i+1}: {e}")

    # 4. PHASE 2: THE NARRATIVE BUILDER (THE ATTORNEY)
    print("\n[4/4] Phase 2: Writing Comprehensive Narrative...")
    all_clinical_data = "\n".join(extracted_notes)
    
    writer_prompt = f"""
    You are a Senior Personal Injury Attorney. 
    Your goal is to write a COMPREHENSIVE MEDICAL CHRONOLOGY based on the raw data below.
    
    INSTRUCTIONS:
    1. WRITE CHRONOLOGICALLY: Start from the earliest date found and move forward.
    2. BE VERBOSE: Do not gloss over visits. If the patient went to Physical Therapy 20 times, describe the span of treatment and the lack of progress.
    3. USE BULLET POINTS FOR FINDINGS: When mentioning an MRI or Exam, bullet point the specific positive findings.
    4. HIGHLIGHT PAIN: Quote the patient's pain complaints frequently to show suffering.
    5. STRUCTURE:
       - Introduction (Accident & Initial ER Visit)
       - The Treatment Course (Group by provider if needed, but keep timeline clear)
       - Diagnostic Findings (MRIs/X-Rays detailed)
       - Final Prognosis/Current Status
    
    RAW CLINICAL DATA:
    {all_clinical_data}
    """
    
    print("      -> Sending data to the King95 (This may take a moment)...")
    
    # We use a clean Try/Except block here. 
    # Ensure all lines inside 'try' are indented by 4 spaces.
    try:
        final_response = client.chat(
            model=WRITER_MODEL, 
            messages=[{'role': 'user', 'content': writer_prompt}],
            options={'temperature': 0.3, 'num_ctx': CONTEXT_SIZE} 
        )
        
        final_text = final_response['message']['content']

        # SAVE OUTPUT
        base_name = os.path.basename(pdf_path).replace(".pdf", "")
        output_filename = os.path.join(os.path.dirname(pdf_path), f"NARRATIVE_{base_name}.txt")
        
        with open(output_filename, "w", encoding="utf-8") as f:
            f.write(f"DETAILED MEDICAL NARRATIVE: {base_name}\n")
            f.write("====================================================\n\n")
            f.write(final_text)
            f.write("\n\n====================================================\n")
            f.write("RAW DATA EXTRACTS (For Reference/Audit):\n")
            f.write(all_clinical_data) 
            
        print(f"\nSUCCESS! Detailed Narrative saved to:\n{output_filename}")

    except Exception as e:
        print(f"[ERROR] Narrative Generation Failed: {e}")
        traceback.print_exc()

if __name__ == "__main__":
    if len(sys.argv) > 1:
        pdf_file = sys.argv[1]
        try:
            run_detailed_generator(pdf_file)
        except Exception as e:
            print(f"\nCRASH: {e}")
            traceback.print_exc()
    else:
        print("ERROR: Please drag and drop a PDF onto the .bat launcher.")
    
    input("\nPress Enter to close...")