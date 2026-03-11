import os
import json
import csv
import traceback
import re
from datetime import datetime
from ollama import Client
from pypdf import PdfReader

# --- LIBRARY CHECK ---
try:
    from docx import Document
    from docx.shared import Inches, Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    import dateparser
except ImportError:
    print("\n[CRITICAL ERROR] Missing libraries!")
    print("You must run this command in terminal: pip install python-docx dateparser\n")
    exit()

# --- CONFIGURATION ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"

# INPUTS
ACCIDENT_DATE = "2025-12-04"
INPUT_FILENAME = "medical_record.pdf"

# OUTPUT FILES
FILE_IMAGING = "1_IMAGING_DEEPSEEK.txt"
FILE_CSV     = "2_CAUSALITY_SPREADSHEET.csv"
FILE_SUMMARY = "3_EXECUTIVE_SUMMARY.txt"
FILE_DOCX    = "4_CAUSALITY_TABLE.docx"

# --- EXECUTION SWITCHES ---
# [TIP] Set these to FALSE if you already finished that step and just want to run the later ones.
RUN_PHASE_1_IMAGING = False
RUN_PHASE_2_CSV     = True
RUN_PHASE_3_SUMMARY = True
RUN_PHASE_4_DOCX    = True   # The new Word Doc generator

# --- THE MODEL ROSTER ---
MODEL_IMAGING = "deepseek-r1:32b"
MODEL_CSV     = "qwen3:32b"       # Robust and fast
MODEL_SUMMARY = "gemma3:27b"      # Good writer

# SETTINGS
CHUNK_SIZE = 10
# ---------------------

def get_client():
    if AT_HOME: return Client(host='http://127.0.0.1:11434')
    return Client(host=HOME_IP_ADDRESS)

def clean_deepseek(content):
    """Removes <think> tags from DeepSeek responses."""
    if "<think>" in content:
        return re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
    return content

def is_valid_text(text_chunk):
    """Checks if a chunk is likely a graph or gibberish."""
    if not text_chunk or len(text_chunk) < 50: return False, "Too short/empty"
    letters = sum(c.isalpha() for c in text_chunk)
    ratio = letters / len(text_chunk)
    if ratio < 0.40: return False, f"Low text density ({ratio:.2%}) - Likely a graph"
    return True, "Valid"

def generate_sorted_word_doc(csv_path, docx_path):
    """Reads the CSV, Sorts by Date, and creates a formatted Word Doc."""
    print(f"\n[PHASE 4] Generating Sorted Word Document...")
    
    if not os.path.exists(csv_path):
        print("   [Error] No CSV found to convert.")
        return

    # 1. READ AND SORT DATA
    data_rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_date = row.get("Date", "")
            # Smart Date Parsing (handles "Jan 5, 23" or "10-02-2024")
            parsed_date = dateparser.parse(raw_date)
            # Default to year 2099 if date is unknown so it goes to the bottom
            sort_key = parsed_date if parsed_date else datetime(2099, 12, 31)
            
            data_rows.append({
                "sort_key": sort_key,
                "Date": raw_date,
                "Location": row.get("Location", ""),
                "Diagnosis": row.get("Diagnosis", ""),
                "Analysis": row.get("Analysis", "")
            })

    # Sort chronological (Oldest first)
    data_rows.sort(key=lambda x: x["sort_key"])
    print(f"   -> Sorted {len(data_rows)} encounters chronologically.")

    # 2. CREATE WORD DOC
    doc = Document()
    doc.add_heading(f'Causality Analysis Table', 0)
    doc.add_paragraph(f'Accident Date: {ACCIDENT_DATE}')

    # Create Table
    table = doc.add_table(rows=1, cols=4)
    table.style = 'Table Grid'
    table.autofit = False 
    
    # Set Column Widths (Date=Small, Analysis=Big)
    # Note: Total width is approx 7 inches usually
    table.columns[0].width = Inches(1.0) # Date
    table.columns[1].width = Inches(1.5) # Location
    table.columns[2].width = Inches(1.5) # Diagnosis
    table.columns[3].width = Inches(3.0) # Analysis

    # Header Row
    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = 'Date'
    hdr_cells[1].text = 'Location'
    hdr_cells[2].text = 'Diagnosis'
    hdr_cells[3].text = 'Causality Analysis'
    
    # Bold Headers
    for cell in hdr_cells:
        for paragraph in cell.paragraphs:
            run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
            run.font.bold = True

    # 3. FILL TABLE
    for row in data_rows:
        row_cells = table.add_row().cells
        row_cells[0].text = row["Date"] or "N/A"
        row_cells[1].text = row["Location"] or ""
        row_cells[2].text = row["Diagnosis"] or ""
        row_cells[3].text = row["Analysis"] or ""

    doc.save(docx_path)
    print(f"   -> Saved formatted report: {docx_path}")

def run_mega_review():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    
    print("--- STARTING MEDICAL LEGAL ENGINE (v3 PRODUCTION) ---")
    client = get_client()
    try: client.list() 
    except: raise ConnectionError("Ollama not connected.")

    # READ PDF
    print(f"2. Reading PDF: {INPUT_FILENAME}...")
    if not os.path.exists(pdf_path): raise FileNotFoundError("PDF not found.")
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Loaded {len(pages)} pages.")
    
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    # ==============================================================================
    # PHASE 1: IMAGING ANALYSIS (DEEPSEEK)
    # ==============================================================================
    if RUN_PHASE_1_IMAGING:
        print(f"\n[PHASE 1] IMAGING ANALYSIS (Model: {MODEL_IMAGING})")
        imaging_reports = []
        trigger_words = ["MRI", "CT ", "X-RAY", "RADIOLOGY", "IMAGING", "ULTRASOUND"]
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk).upper()
            
            # Optimization & Garbage Checks
            if not any(w in chunk_text for w in trigger_words): continue
            valid, reason = is_valid_text(chunk_text)
            if not valid: continue

            print(f"   -> Analyzing Batch {i+1}...")
            prompt = f"""
            You are a Neuroradiology Consultant.
            REVIEW text for DIAGNOSTIC IMAGING reports (MRI, CT, X-Ray, EMG).
            ACCIDENT DATE: {ACCIDENT_DATE}
            
            If no imaging reports found, return JSON: {{ "found": false }}
            
            If found, return JSON with "scans" list:
            - "date": Date of scan
            - "modality": Type/Body Part (e.g. "MRI Left Knee")
            - "impression": Verbatim summary.
            - "mechanism": How a crash causes this (Bio-mechanics).
            
            - "causality_breakdown": A LIST of objects for every major finding. 
                 For each finding, you must provide:
                 1. "finding_name": (e.g. "Meniscal Tear", "Chondromalacia")
                 2. "category": (MUST be "ACUTE", "CHRONIC", or "AGGRAVATED")
                 3. "evidence_quote": "Exact text from report proving this"
                 4. "reasoning": Define the term and explain causality. (e.g. "Fluid in the joint (effusion) indicates recent trauma.")
            
            TEXT:
            {chunk_text}
            """
            
            try:
                response = client.chat(model=MODEL_IMAGING, messages=[{'role': 'user', 'content': prompt}], format='json', options={'temperature': 0.1, 'num_ctx': 14000})
                content = clean_deepseek(response['message']['content'])
                data = json.loads(content)
                if data.get("scans"):
                    print(f"      [!] Found {len(data['scans'])} scan(s).")
                    imaging_reports.extend(data['scans'])
            except Exception as e:
                print(f"      [Error] {e}")

        # SAVE IMAGING
        with open(os.path.join(script_dir, FILE_IMAGING), "w", encoding="utf-8") as f:
            f.write("IMAGING ANALYSIS\n================\n")
            for scan in imaging_reports:
                f.write(f"\nSCAN: {scan.get('modality')} ({scan.get('date')})\nIMPRESSION: {scan.get('impression')}\n")
                for item in scan.get('causality_breakdown', []):
                    f.write(f"   - {item.get('finding_name')}: {item.get('reasoning')}\n")
    else:
        print("\n[PHASE 1] Skipped.")

    # ==============================================================================
    # PHASE 2: CAUSALITY SPREADSHEET (FIXED PROMPT & SAFETY)
    # ==============================================================================
    if RUN_PHASE_2_CSV:
        print(f"\n[PHASE 2] DATA EXTRACTION (Model: {MODEL_CSV})")
        csv_path = os.path.join(script_dir, FILE_CSV)
        
        # Start fresh or append
        mode = "a" if os.path.exists(csv_path) else "w"
        
        with open(csv_path, mode, newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if mode == "w": writer.writerow(["Date", "Location", "Diagnosis", "Analysis"])
            
            for i, start_index in enumerate(chunk_list):
                chunk = pages[start_index : start_index + CHUNK_SIZE]
                chunk_text = "\n".join(chunk)
                
                # Garbage Check
                valid, reason = is_valid_text(chunk_text)
                if not valid:
                    print(f"   -> [AUTO-SKIP] Batch {i+1}: {reason}")
                    continue

                print(f"   -> Extracting Batch {i+1}...")
                
                # --- THE RESTORED ROBUST PROMPT ---
                prompt = f"""
                You are a Medical Data Specialist. ACCIDENT DATE: {ACCIDENT_DATE}
                TASK: Extract medical encounters from the text below.
                
                RETURN JSON with list "encounters". For each encounter, you MUST provide:
                - "date": YYYY-MM-DD
                - "location": Facility or Doctor Name
                - "diagnosis": Specific injury or code (e.g. "Cervical Strain", "M54.5")
                - "causation_analysis": One sentence analyzing if this is related to the accident.
                  (e.g. "Related: Symptoms started immediately after crash" or "Unrelated: Pre-existing condition")
                
                TEXT:
                {chunk_text}
                """
                # ----------------------------------
                
                try:
                    response = client.chat(
                        model=MODEL_CSV,
                        messages=[{'role': 'user', 'content': prompt}],
                        format='json',
                        options={'temperature': 0.1, 'num_ctx': 12000}
                    )
                    content = clean_deepseek(response['message']['content'])
                    data = json.loads(content)
                    
                    items = data.get("encounters", [])
                    
                    # SAFETY CHECK: Handle Capitalized Keys (Diagnosis vs diagnosis)
                    if items:
                        for e in items:
                            date_val = e.get('date') or e.get('Date') or "Unknown"
                            loc_val  = e.get('location') or e.get('Location') or "N/A"
                            diag_val = e.get('diagnosis') or e.get('Diagnosis') or "N/A"
                            caus_val = e.get('causation_analysis') or e.get('Causation_Analysis') or "N/A"
                            
                            writer.writerow([date_val, loc_val, diag_val, caus_val])
                        
                        f.flush()
                        print(f"      -> Saved {len(items)} rows.")
                        
                except Exception as e:
                    print(f"      [Error] Batch {i+1}: {e}")
    else:
        print("\n[PHASE 2] Skipped.")

    # ==============================================================================
    # PHASE 3: NARRATIVE SUMMARY (GEMMA)
    # ==============================================================================
    if RUN_PHASE_3_SUMMARY:
        print(f"\n[PHASE 3] NARRATIVE GENERATION (Model: {MODEL_SUMMARY})")
        chunk_summaries = []
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            
            valid, reason = is_valid_text(chunk_text)
            if not valid: continue

            print(f"   -> Summarizing Batch {i+1}...")
            prompt = f"Summarize medical facts for pages {start_index}-{start_index+len(chunk)}. Focus on Injuries and Treatment.\nTEXT: {chunk_text[:6000]}"
            try:
                response = client.chat(model=MODEL_SUMMARY, messages=[{'role': 'user', 'content': prompt}], options={'temperature': 0.2, 'num_ctx': 12000})
                chunk_summaries.append(response['message']['content'])
            except Exception as e:
                print(f"      [Error] {e}")

        print("   -> Writing Final Report...")
        all_notes = "\n".join(chunk_summaries)
        final_prompt = f"Write a LEGAL EXECUTIVE SUMMARY (Accident Date: {ACCIDENT_DATE}).\nStructure: Pre-Existing, Accident/Injuries, Treatment, Status.\nNOTES:\n{all_notes}"
        
        try:
            final_resp = client.chat(model=MODEL_SUMMARY, messages=[{'role': 'user', 'content': final_prompt}], options={'temperature': 0.2, 'num_ctx': 16000})
            with open(os.path.join(script_dir, FILE_SUMMARY), "w", encoding="utf-8") as f:
                f.write(final_resp['message']['content'])
        except Exception as e:
            print(f"   [Error] Final Summary Failed: {e}")
    else:
        print("\n[PHASE 3] Skipped.")

    # ==============================================================================
    # PHASE 4: WORD DOCUMENT GENERATION
    # ==============================================================================
    if RUN_PHASE_4_DOCX:
        generate_sorted_word_doc(
            os.path.join(script_dir, FILE_CSV),
            os.path.join(script_dir, FILE_DOCX)
        )

    print("\n--- ALL TASKS COMPLETE ---")

if __name__ == "__main__":
    try:
        run_mega_review()
    except Exception as e:
        print("\nCRITICAL ERROR:\n" + traceback.format_exc())
    input("\nPress ENTER to close...")