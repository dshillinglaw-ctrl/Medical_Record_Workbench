import os
import json
import csv
import traceback
import re
import time
from datetime import datetime
from ollama import Client
from pypdf import PdfReader
from pathlib import Path

# --- OPTIONAL IMPORTS ---
try:
    from docx import Document
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False
    print("(!) Warning: 'python-docx' not installed. Word doc export will be skipped.")
    print("    To fix: pip install python-docx")

# --- CONFIGURATION ---
AT_HOME = False
HOME_IP_ADDRESS = "http://100.88.52.108:11434"
INPUT_FILENAME = "medical_record.pdf"

# OUTPUT FILES
FILE_IMAGING = "1_IMAGING_DEEPSEEK.txt"
FILE_CSV     = "2_CAUSALITY_SPREADSHEET.csv"
FILE_SUMMARY = "3_EXECUTIVE_SUMMARY.txt"

# --- THE MODEL ROSTER ---
MODEL_IMAGING = "deepseek-r1:32b"
MODEL_CSV     = "qwen3:32b"       
MODEL_SUMMARY = "gemma3:27b"

# SETTINGS
CHUNK_SIZE = 10
# ---------------------

def get_client():
    if AT_HOME: return Client(host='http://127.0.0.1:11434')
    else: return Client(host=HOME_IP_ADDRESS)

def clean_deepseek(content):
    if not content: return ""
    if "<think>" in content:
        content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL).strip()
    if "```" in content:
        content = re.sub(r'```json', '', content, flags=re.IGNORECASE)
        content = re.sub(r'```', '', content)
    return content.strip()

def is_valid_text(text_chunk):
    if not text_chunk or len(text_chunk) < 50: return False, "Too short"
    letters = sum(c.isalpha() for c in text_chunk)
    ratio = letters / len(text_chunk)
    if ratio < 0.40: return False, "Low text density (Graph/Billing)"
    return True, "Valid"

def parse_date(date_str):
    if not date_str or date_str == "N/A": return datetime.max
    try: return datetime.strptime(date_str, "%Y-%m-%d")
    except:
        try: return datetime.strptime(date_str, "%m/%d/%Y")
        except: return datetime.max

def get_user_inputs():
    """Interactive Menu for Setup"""
    print("\n--- MEDICAL LEGAL ENGINE V7: DOWNLOADS BYPASS ---")
    
    while True:
        date_input = input("ENTER ACCIDENT DATE (YYYY-MM-DD): ").strip()
        try:
            datetime.strptime(date_input, "%Y-%m-%d")
            break
        except ValueError:
            print("(!) Invalid format. Please use YYYY-MM-DD (e.g., 2025-08-01)")
    
    print("\nSELECT TASKS TO RUN (Y/N):")
    p1 = input("   [1] Imaging Analysis (DeepSeek)? ").strip().lower().startswith('y')
    p2 = input("   [2] Causality Spreadsheet (Qwen)? ").strip().lower().startswith('y')
    p3 = input("   [3] Executive Summary (Gemma)?   ").strip().lower().startswith('y')
    
    return date_input, p1, p2, p3

def get_downloads_path():
    """Returns the path to the user's Downloads folder."""
    return str(Path.home() / "Downloads")

def create_word_doc_bypass(sorted_data, accident_date):
    """
    Saves the Word Doc specifically to the Downloads folder 
    to avoid OneDrive/Sync locking issues.
    """
    if not HAS_DOCX: return

    try:
        doc = Document()
        doc.add_heading('Medical Causality Analysis', 0)
        doc.add_paragraph(f"Accident Date: {accident_date}")
        
        table = doc.add_table(rows=1, cols=4)
        table.style = 'Table Grid'
        hdr_cells = table.rows[0].cells
        hdr_cells[0].text = 'Date'
        hdr_cells[1].text = 'Location'
        hdr_cells[2].text = 'Diagnosis'
        hdr_cells[3].text = 'Causation Analysis'
        
        for row in sorted_data:
            cells = table.add_row().cells
            cells[0].text = str(row['date'])
            cells[1].text = str(row['location'])
            cells[2].text = str(row['diagnosis'])
            cells[3].text = str(row['analysis'])
        
        # SAVE TO DOWNLOADS
        filename = f"CAUSALITY_REPORT_{int(time.time())}.docx"
        save_path = os.path.join(get_downloads_path(), filename)
        
        doc.save(save_path)
        print(f"   -> [SUCCESS] Word Doc saved to DOWNLOADS folder: {filename}")
        
    except Exception as e:
        print(f"   [!] Word export failed even in Downloads: {e}")

def run_mega_review():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    pdf_path = os.path.join(script_dir, INPUT_FILENAME)
    
    # --- INTERACTIVE SETUP ---
    ACCIDENT_DATE, RUN_PHASE_1_IMAGING, RUN_PHASE_2_CSV, RUN_PHASE_3_SUMMARY = get_user_inputs()
    
    print("\n--- INITIALIZING ENGINE ---")
    client = get_client()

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
        trigger_words = ["MRI", "CT ", "X-RAY", "RADIOLOGY", "IMAGING"]
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            
            if not any(word in chunk_text.upper() for word in trigger_words): continue
            
            valid, reason = is_valid_text(chunk_text)
            if not valid: continue

            safe_text = chunk_text[:15000]
            print(f"   -> Analyzing Batch {i+1}...")
            
            prompt = f"""
            You are a Neuroradiologist. ACCIDENT DATE: {ACCIDENT_DATE}
            REVIEW text for IMAGING reports (MRI, CT, X-RAY).
            Return JSON with "scans" list. Each scan: "modality", "date", "impression".
            If none found, return empty JSON.
            TEXT: {safe_text}
            """
            
            try:
                response = client.chat(
                    model=MODEL_IMAGING,
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.1, 'num_predict': 1000, 'num_ctx': 8192}
                )
                content = clean_deepseek(response['message']['content'])
                if content:
                    data = json.loads(content)
                    if data.get("scans"):
                        scans = data['scans'] if isinstance(data['scans'], list) else [data['scans']]
                        imaging_reports.extend(scans)
                        print(f"      [!] Found {len(scans)} scan(s).")
            
            except Exception as e:
                print(f"      [Error] Batch {i+1}: {e}")

        # Save Imaging
        with open(os.path.join(script_dir, FILE_IMAGING), "w", encoding="utf-8") as f:
            for scan in imaging_reports:
                if isinstance(scan, dict):
                    f.write(f"\nSCAN: {scan.get('modality')} ({scan.get('date')})\nIMPRESSION: {scan.get('impression')}\n")
    else:
        print("\n[PHASE 1] Skipped.")

    # ==============================================================================
    # PHASE 2: CAUSALITY SPREADSHEET
    # ==============================================================================
    if RUN_PHASE_2_CSV:
        print(f"\n[PHASE 2/3] DATA EXTRACTION (Model: {MODEL_CSV})")
        all_encounters = [] 
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            
            valid, reason = is_valid_text(chunk_text)
            if not valid: continue
            
            safe_text = chunk_text[:12000]
            print(f"   -> Extracting Batch {i+1}...")
            
            prompt = f"""
            ACCIDENT DATE: {ACCIDENT_DATE}
            Extract medical encounters to JSON "encounters".
            Each encounter must have:
            - "date" (YYYY-MM-DD)
            - "location"
            - "diagnosis"
            - "rating": One of [RELATED, LIKELY RELATED, UNRELATED]
            - "analysis": Brief explanation of the rating.
            TEXT:
            {safe_text}
            """
            
            try:
                response = client.chat(
                    model=MODEL_CSV,
                    messages=[{'role': 'user', 'content': prompt}],
                    format='json',
                    options={'temperature': 0.1, 'num_ctx': 10000, 'num_predict': 1500}
                )
                content = clean_deepseek(response['message']['content'])
                if content:
                    data = json.loads(content)
                    batch = data.get("encounters", [])
                    if isinstance(batch, dict): batch = [batch]
                    if batch:
                        print(f"      -> Found {len(batch)} items.")
                        all_encounters.extend(batch)
            except Exception as e:
                print(f"      [Error] {e}")

        # SORT & SAVE CSV
        print("   -> Sorting encounters by date...")
        all_encounters.sort(key=lambda x: parse_date(x.get('date', 'N/A')))
        
        csv_path = os.path.join(script_dir, FILE_CSV)
        try:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Date", "Location", "Diagnosis", "Analysis"])
                for e in all_encounters:
                    rating = e.get('rating', 'UNKNOWN').upper()
                    analysis_text = e.get('analysis', '')
                    full_analysis = f"[{rating}] {analysis_text}"
                    e['analysis'] = full_analysis 
                    writer.writerow([
                        e.get('date', 'N/A'), 
                        e.get('location', 'N/A'), 
                        e.get('diagnosis', 'N/A'), 
                        full_analysis
                    ])
            print(f"   -> Saved Sorted CSV: {FILE_CSV}")
        except PermissionError:
             print(f"   [!] Error: Could not save CSV. {FILE_CSV} is open.")
        
        # SAVE WORD DOC (BYPASS METHOD)
        create_word_doc_bypass(all_encounters, ACCIDENT_DATE)

    else:
         print("\n[PHASE 2] Skipped.")

    # ==============================================================================
    # PHASE 3: EXECUTIVE SUMMARY
    # ==============================================================================
    if RUN_PHASE_3_SUMMARY:
        print(f"\n[PHASE 3/3] NARRATIVE GENERATION (Model: {MODEL_SUMMARY})")
        batch_notes = []
        
        for i, start_index in enumerate(chunk_list):
            chunk = pages[start_index : start_index + CHUNK_SIZE]
            chunk_text = "\n".join(chunk)
            if not is_valid_text(chunk_text)[0]: continue
            
            safe_text = chunk_text[:6000]
            print(f"   -> Scanning Batch {i+1}...")
            
            try:
                response = client.chat(
                    model=MODEL_SUMMARY, 
                    messages=[{'role': 'user', 'content': f"Identify key medical events. Bullet points only. TEXT: {safe_text}"}],
                    options={'num_predict': 1000}
                )
                batch_notes.append(f"BATCH {i+1} NOTES:\n{response['message']['content']}\n")
            except Exception as e:
                print(f"      [Error] {e}")

        print("   -> Generating Final Executive Summary...")
        combined_notes = "\n".join(batch_notes)
        
        final_prompt = f"""
        You are a Senior Attorney.
        Write ONE cohesive Executive Summary of the client's medical course.
        Narrative flow only. No bullet lists of dates.
        RAW NOTES:
        {combined_notes[:25000]}
        """
        
        try:
            response = client.chat(
                model=MODEL_SUMMARY, 
                messages=[{'role': 'user', 'content': final_prompt}],
                options={'num_ctx': 32000}
            )
            with open(os.path.join(script_dir, FILE_SUMMARY), "w", encoding="utf-8") as f:
                f.write(response['message']['content'])
            print(f"   -> Saved Final Narrative to {FILE_SUMMARY}")
        except Exception as e:
            print(f"   -> [Error] Final summary failed: {e}")

    print("\n--- ALL TASKS COMPLETE ---")

if __name__ == "__main__":
    try:
        run_mega_review()
    except Exception as e:
        print(traceback.format_exc())
    input("Press ENTER to close...")