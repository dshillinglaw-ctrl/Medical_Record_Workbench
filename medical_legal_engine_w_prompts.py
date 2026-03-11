import os
import json
import csv
import traceback
import re
import sys
from datetime import datetime
from ollama import Client
from pypdf import PdfReader

# --- LIBRARY CHECK ---
try:
    from docx import Document
    from docx.shared import Inches, Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    import dateparser
except ImportError:
    print("\n[CRITICAL ERROR] Missing libraries!")
    print("Run this command: pip install python-docx dateparser\n")
    exit()

# --- CONFIGURATION (DEFAULTS) ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"

# These are now just "Defaults" in case you press Enter
DEFAULT_ACCIDENT_DATE = "2025-08-06"
INPUT_FILENAME = "medical_record.pdf" 

# --- MODEL ROSTER ---
MODEL_IMAGING = "deepseek-r1:32b"
MODEL_CSV     = "qwen3:32b"
MODEL_SUMMARY = "gemma3:27b"
CHUNK_SIZE = 10

# --- GLOBAL SETTINGS (Will be set by user) ---
ACCIDENT_DATE = ""
RUN_PHASE_1 = False
RUN_PHASE_2 = False
RUN_PHASE_3 = False
RUN_PHASE_4 = False

# ---------------------

def get_client():
    if AT_HOME: return Client(host='http://127.0.0.1:11434')
    return Client(host=HOME_IP_ADDRESS)

def clean_deepseek(content):
    if "<think>" in content:
        return re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
    return content

def is_valid_text(text_chunk):
    if not text_chunk or len(text_chunk) < 50: return False, "Too short"
    letters = sum(c.isalpha() for c in text_chunk)
    ratio = letters / len(text_chunk)
    if ratio < 0.40: return False, f"Low text density ({ratio:.2%})"
    return True, "Valid"

def get_user_inputs():
    """INTERACTIVE SETUP WIZARD"""
    global ACCIDENT_DATE, RUN_PHASE_1, RUN_PHASE_2, RUN_PHASE_3, RUN_PHASE_4, INPUT_FILENAME
    
    print("\n========================================")
    print("   MEDICAL LEGAL ENGINE - SETUP")
    print("========================================\n")

    # 1. FILE CHECK
    # Did we get a file from Drag-and-Drop?
    if len(sys.argv) > 1:
        INPUT_FILENAME = sys.argv[1]
        print(f"File Selected: {os.path.basename(INPUT_FILENAME)}")
    else:
        # Ask user for filename if not dragged
        f_input = input(f"Enter PDF Filename [Default: {INPUT_FILENAME}]: ").strip()
        if f_input: INPUT_FILENAME = f_input.replace('"', '') # Remove quotes if pasted
        print(f"Using File: {INPUT_FILENAME}")

    # 2. ACCIDENT DATE
    print(f"\n--- CASE DETAILS ---")
    d_input = input(f"Enter Accident Date [Default: {DEFAULT_ACCIDENT_DATE}]: ").strip()
    ACCIDENT_DATE = d_input if d_input else DEFAULT_ACCIDENT_DATE
    print(f"-> Using Date: {ACCIDENT_DATE}")

    # 3. PHASE SELECTION
    def ask_yn(question, default_yes=True):
        choices = " [Y/n]" if default_yes else " [y/N]"
        ans = input(f"{question}{choices}: ").strip().lower()
        if not ans: return default_yes
        return ans.startswith('y')

    print(f"\n--- JOB CONFIGURATION ---")
    RUN_PHASE_1 = ask_yn("1. Run Imaging Analysis (DeepSeek)?", default_yes=True)
    RUN_PHASE_2 = ask_yn("2. Run Data Extraction (Qwen)?",      default_yes=True)
    RUN_PHASE_3 = ask_yn("3. Run Narrative Summary (Gemma)?",     default_yes=True)
    RUN_PHASE_4 = ask_yn("4. Generate Word Doc?",                 default_yes=True)
    print("\n----------------------------------------\n")


def generate_sorted_word_doc(script_dir, csv_filename, docx_filename):
    print(f"\n[PHASE 4] Generating Sorted Word Document...")
    csv_path = os.path.join(script_dir, csv_filename)
    docx_path = os.path.join(script_dir, docx_filename)
    
    if not os.path.exists(csv_path):
        print("   [Error] No CSV found to convert.")
        return

    data_rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_date = row.get("Date", "")
            parsed_date = dateparser.parse(raw_date)
            sort_key = parsed_date if parsed_date else datetime(2099, 12, 31)
            data_rows.append({
                "sort_key": sort_key, "Date": raw_date,
                "Location": row.get("Location", ""),
                "Diagnosis": row.get("Diagnosis", ""),
                "Analysis": row.get("Analysis", "")
            })

    data_rows.sort(key=lambda x: x["sort_key"])
    print(f"   -> Sorted {len(data_rows)} encounters.")

    doc = Document()
    doc.add_heading(f'Causality Analysis Table', 0)
    doc.add_paragraph(f'Accident Date: {ACCIDENT_DATE}')
    table = doc.add_table(rows=1, cols=4); table.style = 'Table Grid'
    table.columns[0].width = Inches(1.0)
    table.columns[3].width = Inches(3.0)
    
    hdrs = table.rows[0].cells
    hdrs[0].text = 'Date'; hdrs[1].text = 'Location'; hdrs[2].text = 'Diagnosis'; hdrs[3].text = 'Analysis'
    for c in hdrs: c.paragraphs[0].runs[0].font.bold = True

    for row in data_rows:
        rc = table.add_row().cells
        rc[0].text = row["Date"]; rc[1].text = row["Location"]
        rc[2].text = row["Diagnosis"]; rc[3].text = row["Analysis"]

    doc.save(docx_path)
    print(f"   -> Saved: {os.path.basename(docx_path)}")

def run_mega_review():
    # 1. RUN THE INTERVIEW
    get_user_inputs()
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    
    # Generate output filenames based on input filename
    base_name = os.path.splitext(INPUT_FILENAME)[0]
    FILE_IMAGING = f"{base_name}_IMAGING.txt"
    FILE_CSV     = f"{base_name}_DATA.csv"
    FILE_SUMMARY = f"{base_name}_SUMMARY.txt"
    FILE_DOCX    = f"{base_name}_REPORT.docx"

    print("--- STARTING ENGINE ---")
    client = get_client()
    try: client.list() 
    except: raise ConnectionError("Ollama not connected.")

    if not os.path.exists(pdf_path): raise FileNotFoundError(f"PDF {INPUT_FILENAME} not found.")
    reader = PdfReader(pdf_path)
    pages = [p.extract_text() or "" for p in reader.pages]
    print(f"   -> Loaded {len(pages)} pages.")
    chunk_list = list(range(0, len(pages), CHUNK_SIZE))
    
    # --- PHASE 1 ---
    if RUN_PHASE_1:
        print(f"\n[PHASE 1] IMAGING ANALYSIS ({MODEL_IMAGING})")
        reports = []
        triggers = ["MRI", "CT ", "X-RAY", "RADIOLOGY", "IMAGING"]
        
        for i, idx in enumerate(chunk_list):
            chunk = pages[idx:idx+CHUNK_SIZE]; txt = "\n".join(chunk).upper()
            if not any(w in txt for w in triggers): continue
            
            print(f"   -> Batch {i+1}...")
            # RESTORED FULL PROMPT
            prompt = f"""
            You are a Neuroradiology Consultant. ACCIDENT DATE: {ACCIDENT_DATE}
            REVIEW text for DIAGNOSTIC IMAGING (MRI, CT, X-Ray).
            Return JSON with "scans" list:
            - "date", "modality", "impression", "mechanism"
            - "causality_breakdown": List of {{ "finding_name", "category" (ACUTE/CHRONIC), "reasoning" }}
            TEXT: {txt}
            """
            try:
                resp = client.chat(model=MODEL_IMAGING, messages=[{'role':'user','content':prompt}], format='json', options={'temp':0.1})
                data = json.loads(clean_deepseek(resp['message']['content']))
                if data.get("scans"): reports.extend(data['scans'])
            except: pass

        with open(os.path.join(script_dir, FILE_IMAGING), "w", encoding="utf-8") as f:
            f.write(f"IMAGING ANALYSIS ({ACCIDENT_DATE})\n================\n")
            for s in reports:
                f.write(f"\nSCAN: {s.get('modality')} ({s.get('date')})\nIMPRESSION: {s.get('impression')}\n")
                for c in s.get('causality_breakdown',[]): f.write(f"   - {c.get('category')}: {c.get('finding_name')} ({c.get('reasoning')})\n")

    # --- PHASE 2 ---
    if RUN_PHASE_2:
        print(f"\n[PHASE 2] DATA EXTRACTION ({MODEL_CSV})")
        csv_path = os.path.join(script_dir, FILE_CSV)
        mode = "a" if os.path.exists(csv_path) else "w"
        
        with open(csv_path, mode, newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if mode == "w": w.writerow(["Date", "Location", "Diagnosis", "Analysis"])
            
            for i, idx in enumerate(chunk_list):
                chunk = pages[idx:idx+CHUNK_SIZE]; txt = "\n".join(chunk)
                if not is_valid_text(txt)[0]: 
                    print(f"   -> [SKIP] Batch {i+1} (Graph/Junk)"); continue

                print(f"   -> Batch {i+1}...")
                # RESTORED ROBUST PROMPT
                prompt = f"""
                Medical Data Specialist. ACCIDENT DATE: {ACCIDENT_DATE}
                Extract encounters to JSON "encounters":
                - "date", "location", "diagnosis", "causation_analysis" (Related vs Unrelated)
                TEXT: {txt}
                """
                try:
                    resp = client.chat(model=MODEL_CSV, messages=[{'role':'user','content':prompt}], format='json', options={'temp':0.1})
                    data = json.loads(clean_deepseek(resp['message']['content']))
                    items = data.get("encounters", [])
                    if items:
                        for e in items:
                            w.writerow([
                                e.get('date') or e.get('Date'), 
                                e.get('location') or e.get('Location'),
                                e.get('diagnosis') or e.get('Diagnosis'),
                                e.get('causation_analysis') or e.get('Causation_Analysis')
                            ])
                        f.flush()
                        print(f"      -> Saved {len(items)} rows.")
                except: pass

    # --- PHASE 3 ---
    if RUN_PHASE_3:
        print(f"\n[PHASE 3] SUMMARY ({MODEL_SUMMARY})")
        sums = []
        for i, idx in enumerate(chunk_list):
            chunk = pages[idx:idx+CHUNK_SIZE]; txt = "\n".join(chunk)
            if not is_valid_text(txt)[0]: continue
            print(f"   -> Summarizing Batch {i+1}...")
            try:
                resp = client.chat(model=MODEL_SUMMARY, messages=[{'role':'user','content':f"Summarize medical facts:\n{txt[:6000]}"}])
                sums.append(resp['message']['content'])
            except: pass
        
        print("   -> Writing Final Report...")
        final = client.chat(model=MODEL_SUMMARY, messages=[{'role':'user','content':f"Write LEGAL EXECUTIVE SUMMARY. Accident: {ACCIDENT_DATE}\nNOTES:\n" + "\n".join(sums)}])
        with open(os.path.join(script_dir, FILE_SUMMARY), "w", encoding="utf-8") as f: f.write(final['message']['content'])

    # --- PHASE 4 ---
    if RUN_PHASE_4:
        generate_sorted_word_doc(script_dir, FILE_CSV, FILE_DOCX)

    print("\n--- DONE ---")

if __name__ == "__main__":
    try: run_mega_review()
    except Exception as e: print(traceback.format_exc())
    input("Press ENTER to close...")