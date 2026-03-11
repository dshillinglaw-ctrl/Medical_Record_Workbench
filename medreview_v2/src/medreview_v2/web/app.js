const bootCapabilities = window.__MEDREVIEW_CAPABILITIES__ || null;

const state = {
  presets: [],
  selectedFiles: [],
  fileStore: null,
  activeWorkflow: 'imaging',
  activeJobId: null,
  jobPollHandle: null,
  savedReviews: [],
  qaByReport: {},
  results: {
    imaging: null,
    chronology: null,
  },
  ocr: {
    available: false,
    engine: 'tesseract',
    path: '',
  },
};

const elements = {
  tabImaging: document.getElementById('tab-imaging'),
  tabChronology: document.getElementById('tab-chronology'),
  fileInput: document.getElementById('pdf-file'),
  folderInput: document.getElementById('pdf-folder'),
  dropZone: document.getElementById('drop-zone'),
  chooseFilesButton: document.getElementById('choose-files-button'),
  chooseFolderButton: document.getElementById('choose-folder-button'),
  clearFilesButton: document.getElementById('clear-files-button'),
  filePill: document.getElementById('file-pill'),
  fileList: document.getElementById('file-list'),
  accidentDate: document.getElementById('accident-date'),
  providerPreset: document.getElementById('provider-preset'),
  ocrMode: document.getElementById('ocr-mode'),
  caseLabel: document.getElementById('case-label'),
  clientName: document.getElementById('client-name'),
  modelOverride: document.getElementById('model-override'),
  presetModel: document.getElementById('preset-model'),
  presetKind: document.getElementById('preset-kind'),
  presetNote: document.getElementById('preset-note'),
  presetApi: document.getElementById('preset-api'),
  presetAliases: document.getElementById('preset-aliases'),
  ocrCard: document.getElementById('ocr-card'),
  healthcheckButton: document.getElementById('healthcheck-button'),
  runButton: document.getElementById('run-button'),
  jobPanel: document.getElementById('job-panel'),
  jobMessage: document.getElementById('job-message'),
  jobStage: document.getElementById('job-stage'),
  jobElapsed: document.getElementById('job-elapsed'),
  jobEta: document.getElementById('job-eta'),
  jobProgressTrack: document.getElementById('job-progress-track'),
  jobProgressFill: document.getElementById('job-progress-fill'),
  statusBanner: document.getElementById('status-banner'),
  resultsTitle: document.getElementById('results-title'),
  detailsTitle: document.getElementById('details-title'),
  runMeta: document.getElementById('run-meta'),
  summaryGrid: document.getElementById('summary-grid'),
  comparisonBlock: document.getElementById('comparison-block'),
  comparisonList: document.getElementById('comparison-list'),
  notesList: document.getElementById('notes-list'),
  detailsList: document.getElementById('details-list'),
  markdownReport: document.getElementById('markdown-report'),
  savedReviewSelect: document.getElementById('saved-review-select'),
  refreshReviewsButton: document.getElementById('refresh-reviews-button'),
  loadReviewButton: document.getElementById('load-review-button'),
  savedReviewNote: document.getElementById('saved-review-note'),
  qaReportLabel: document.getElementById('qa-report-label'),
  qaLogPath: document.getElementById('qa-log-path'),
  qaQuestion: document.getElementById('qa-question'),
  askReviewButton: document.getElementById('ask-review-button'),
  qaHistory: document.getElementById('qa-history'),
};

function setStatus(message, isError = false) {
  if (!elements.statusBanner) {
    return;
  }
  elements.statusBanner.textContent = message;
  elements.statusBanner.classList.remove('hidden', 'error');
  if (isError) {
    elements.statusBanner.classList.add('error');
  } else {
    elements.statusBanner.classList.remove('error');
  }
}

function clearStatus() {
  if (!elements.statusBanner) {
    return;
  }
  elements.statusBanner.classList.add('hidden');
  elements.statusBanner.textContent = '';
  elements.statusBanner.classList.remove('error');
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function ensureElements() {
  const missing = Object.entries(elements)
    .filter(([, value]) => !value)
    .map(([name]) => name);
  if (missing.length) {
    throw new Error(`The GUI is missing required page elements: ${missing.join(', ')}`);
  }
}

function formatDuration(seconds) {
  const totalSeconds = Math.max(0, Math.round(seconds || 0));
  const minutes = Math.floor(totalSeconds / 60);
  const remainder = totalSeconds % 60;
  if (minutes < 1) {
    return `${remainder}s`;
  }
  return `${minutes}m ${String(remainder).padStart(2, '0')}s`;
}

function formatDisplayDate(value) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return value || 'Unknown';
  }
  const [year, month, day] = value.split('-');
  return `${month}-${day}-${year}`;
}

function formatDisplayTimestamp(value) {
  if (!value) {
    return 'Unknown time';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString();
}

function getActivePayload() {
  return state.results[state.activeWorkflow] || null;
}

function getActiveReportPath() {
  const payload = getActivePayload();
  return payload && payload.json_report_path ? payload.json_report_path : '';
}

function setBusy(isBusy, message = '') {
  elements.runButton.disabled = isBusy;
  elements.healthcheckButton.disabled = isBusy;
  elements.refreshReviewsButton.disabled = isBusy;
  elements.loadReviewButton.disabled = isBusy;
  elements.askReviewButton.disabled = isBusy || !getActiveReportPath();
  if (message) {
    setStatus(message, false);
  }
}

function showJobPanel(job) {
  elements.jobPanel.classList.remove('hidden');
  elements.jobMessage.textContent = job.message || 'Working...';
  elements.jobStage.textContent = `Stage: ${job.stage || 'running'}`;
  elements.jobElapsed.textContent = `Elapsed: ${formatDuration(job.elapsed_seconds)}`;
  elements.jobEta.textContent = job.estimated_seconds_remaining !== null
    ? `Rough ETA: ${formatDuration(job.estimated_seconds_remaining)}`
    : 'Rough ETA: calculating';

  if (job.estimated_total_seconds) {
    const ratio = Math.max(0.05, Math.min(0.98, (job.elapsed_seconds || 0) / job.estimated_total_seconds));
    elements.jobProgressTrack.classList.remove('indeterminate');
    elements.jobProgressFill.style.width = `${ratio * 100}%`;
    return;
  }

  if (job.total_steps > 0) {
    const ratio = Math.max(0.08, Math.min(0.98, job.current_step / job.total_steps));
    elements.jobProgressTrack.classList.remove('indeterminate');
    elements.jobProgressFill.style.width = `${ratio * 100}%`;
  } else {
    elements.jobProgressTrack.classList.add('indeterminate');
    elements.jobProgressFill.style.width = '35%';
  }
}

function hideJobPanel() {
  elements.jobPanel.classList.add('hidden');
  elements.jobProgressTrack.classList.add('indeterminate');
  elements.jobProgressFill.style.width = '35%';
}

function getSelectedPreset() {
  return state.presets.find((item) => item.name === elements.providerPreset.value) || state.presets[0] || null;
}

function renderPresetCard() {
  const preset = getSelectedPreset();
  if (!preset) {
    elements.presetModel.textContent = 'No presets loaded';
    elements.presetKind.textContent = '';
    elements.presetNote.textContent = 'The model preset list did not load.';
    return;
  }

  elements.presetModel.textContent = `${preset.model}`;
  elements.presetKind.textContent = preset.kind;
  elements.presetNote.textContent = preset.note;

  if (preset.api_key_env) {
    elements.presetApi.textContent = `Requires ${preset.api_key_env} in your PowerShell environment.`;
    elements.presetApi.classList.remove('hidden');
  } else {
    elements.presetApi.classList.add('hidden');
    elements.presetApi.textContent = '';
  }

  if (preset.aliases) {
    elements.presetAliases.textContent = `Aliases: ${preset.aliases}`;
    elements.presetAliases.classList.remove('hidden');
  } else {
    elements.presetAliases.classList.add('hidden');
    elements.presetAliases.textContent = '';
  }

  if (state.ocr.available) {
    elements.ocrCard.textContent = `OCR fallback is available through ${state.ocr.engine} at ${state.ocr.path}. Auto mode will only OCR pages that look image-only or low-text.`;
  } else {
    elements.ocrCard.textContent = 'OCR fallback is not currently available on this machine. Auto and Force modes will fall back to embedded PDF text only until Tesseract is installed.';
  }
}

function getDisplayFileName(file) {
  return file.webkitRelativePath || file.name || 'medical_record.pdf';
}

function buildFileIdentity(file) {
  return `${getDisplayFileName(file).toLowerCase()}::${file.size || 0}::${file.lastModified || 0}`;
}

function summarizeSelectedFiles(files) {
  const totalBytes = files.reduce((sum, file) => sum + (file.size || 0), 0);
  const sizeMb = (totalBytes / (1024 * 1024)).toFixed(2);
  if (files.length === 1) {
    return `${getDisplayFileName(files[0])} - ${sizeMb} MB`;
  }
  return `${files.length} PDFs - ${sizeMb} MB total`;
}

function renderSelectedFileList(files) {
  if (!files.length) {
    elements.fileList.classList.add('hidden');
    elements.fileList.innerHTML = '';
    return;
  }

  const preview = files.slice(0, 8).map((file, index) => `
    <div class="file-list-item">${index + 1}. ${escapeHtml(getDisplayFileName(file))}</div>
  `).join('');
  const remainder = files.length > 8
    ? `<div class="file-list-more">+ ${files.length - 8} more PDF(s)</div>`
    : '';

  elements.fileList.classList.remove('hidden');
  elements.fileList.innerHTML = `
    <span class="file-list-title">Selected Source PDFs</span>
    ${preview}
    ${remainder}
  `;
}

function clearSelectedFiles() {
  state.selectedFiles = [];
  state.fileStore = typeof DataTransfer === 'function' ? new DataTransfer() : null;
  elements.fileInput.value = '';
  elements.folderInput.value = '';
  if (state.fileStore) {
    try {
      elements.fileInput.files = state.fileStore.files;
    } catch (error) {
      // Some browsers do not allow assigning a FileList back onto the input.
    }
  }
  elements.filePill.classList.add('hidden');
  elements.filePill.textContent = '';
  renderSelectedFileList([]);
}

function setSelectedFiles(files, options = {}) {
  const append = Boolean(options.append);
  const incomingPdfFiles = Array.from(files || []).filter((file) => /\.pdf$/i.test(getDisplayFileName(file)));
  const merged = [];
  const seen = new Set();
  const baseFiles = append
    ? (state.fileStore ? Array.from(state.fileStore.files || []) : state.selectedFiles)
    : [];

  [...baseFiles, ...incomingPdfFiles].forEach((file) => {
    const identity = buildFileIdentity(file);
    if (seen.has(identity)) {
      return;
    }
    seen.add(identity);
    merged.push(file);
  });

  state.selectedFiles = merged;
  if (state.fileStore) {
    state.fileStore = new DataTransfer();
    merged.forEach((file) => state.fileStore.items.add(file));
    try {
      elements.fileInput.files = state.fileStore.files;
    } catch (error) {
      // Some browsers do not allow assigning a FileList back onto the input.
    }
  }

  if (!merged.length) {
    clearSelectedFiles();
    return;
  }

  elements.filePill.textContent = summarizeSelectedFiles(merged);
  elements.filePill.classList.remove('hidden');
  renderSelectedFileList(merged);

  if (!elements.caseLabel.value.trim()) {
    const stem = getDisplayFileName(merged[0]).replace(/\.pdf$/i, '');
    elements.caseLabel.placeholder = stem;
  }
}

function summaryCard(label, value) {
  return `
    <div class="summary-card">
      <span class="summary-label">${escapeHtml(label)}</span>
      <div class="summary-value">${escapeHtml(value)}</div>
    </div>
  `;
}

function renderSavedReviewOptions() {
  const activeReportPath = getActiveReportPath();
  if (!state.savedReviews.length) {
    elements.savedReviewSelect.innerHTML = '<option value="">No saved reviews found yet</option>';
    elements.savedReviewSelect.disabled = true;
    elements.loadReviewButton.disabled = true;
    elements.savedReviewNote.textContent = 'Run a chronology or imaging review to start building a saved-review library in the outputs folder.';
    return;
  }

  elements.savedReviewSelect.disabled = false;
  elements.loadReviewButton.disabled = false;
  elements.savedReviewSelect.innerHTML = state.savedReviews.map((item) => {
    return `<option value="${escapeHtml(item.json_report_path)}">${escapeHtml(item.label)}</option>`;
  }).join('');

  const remembered = activeReportPath || elements.savedReviewSelect.value;
  if (remembered && state.savedReviews.some((item) => item.json_report_path === remembered)) {
    elements.savedReviewSelect.value = remembered;
  }
  elements.savedReviewNote.textContent = `${state.savedReviews.length} saved review(s) found in the outputs folder.`;
}

function renderQaPanel() {
  const payload = getActivePayload();
  const reportPath = getActiveReportPath();
  if (!payload || !reportPath) {
    elements.qaReportLabel.textContent = 'Run or open a saved review to ask follow-up questions.';
    elements.qaLogPath.textContent = '';
    elements.qaHistory.className = 'qa-history empty-state';
    elements.qaHistory.textContent = 'Open a saved review or finish a new one to start a grounded Q&A thread.';
    elements.askReviewButton.disabled = true;
    return;
  }

  const savedMeta = payload.saved_review || {};
  elements.qaReportLabel.textContent = savedMeta.label || `Loaded review: ${payload.result.case_id || 'Current review'}`;
  elements.qaLogPath.textContent = payload.qa_log_path ? `Transcript: ${payload.qa_log_path}` : '';
  elements.askReviewButton.disabled = false;

  const history = state.qaByReport[reportPath] || payload.qa_history || [];
  state.qaByReport[reportPath] = history;
  if (!history.length) {
    elements.qaHistory.className = 'qa-history empty-state';
    elements.qaHistory.textContent = 'No saved Q&A yet for this review. Ask a question to start the transcript.';
    return;
  }

  const rendered = history.slice().reverse().map((item) => {
    return `
      <article class="qa-entry">
        <p class="qa-entry-meta">${escapeHtml(formatDisplayTimestamp(item.asked_at || ''))} - ${escapeHtml(item.model_name || 'Unknown model')}</p>
        <p><strong>Question:</strong> ${escapeHtml(item.question || '')}</p>
        <p><strong>Answer:</strong> ${escapeHtml(item.answer || '')}</p>
      </article>
    `;
  }).join('');
  elements.qaHistory.className = 'qa-history';
  elements.qaHistory.innerHTML = rendered;
}

function applyLoadedReportPayload(payload) {
  if (!payload || !payload.workflow) {
    return;
  }
  state.results[payload.workflow] = payload;
  state.activeWorkflow = payload.workflow;
  if (payload.json_report_path) {
    state.qaByReport[payload.json_report_path] = payload.qa_history || state.qaByReport[payload.json_report_path] || [];
  }
  renderSavedReviewOptions();
  renderWorkflowState();
}

function renderNotes(notes) {
  if (!notes || notes.length === 0) {
    elements.notesList.className = 'notes-list empty-state';
    elements.notesList.textContent = 'No notes were returned.';
    return;
  }

  elements.notesList.className = 'notes-list';
  elements.notesList.innerHTML = notes
    .map((note) => `<div class="note-item">${escapeHtml(note)}</div>`)
    .join('');
}

function renderImagingDetails(studies) {
  if (!studies || studies.length === 0) {
    elements.detailsList.className = 'studies-list empty-state';
    elements.detailsList.textContent = 'No imaging studies were extracted.';
    return;
  }

  elements.detailsList.className = 'studies-list';
  elements.detailsList.innerHTML = studies.map((study) => {
    const findings = (study.findings || []).map((finding) => `
      <div class="finding-card">
        <strong>${escapeHtml(finding.finding_name || 'Unnamed finding')}</strong>
        <div class="finding-classification">${escapeHtml(finding.classification || 'INDETERMINATE')}</div>
        <p class="finding-meta">Pages: ${escapeHtml((finding.source_pages || []).join(', ') || 'Unknown')}</p>
        <p>${escapeHtml(finding.evidence_quote || 'No quote provided.')}</p>
        <p><strong>Why:</strong> ${escapeHtml(finding.reasoning || 'No reasoning provided.')}</p>
        <p><strong>Defense:</strong> ${escapeHtml(finding.defense_interpretation || 'No defense reading provided.')}</p>
      </div>
    `).join('');

    const bodyPart = study.body_part ? ` - ${escapeHtml(study.body_part)}` : '';
    return `
      <article class="study-card">
        <div class="study-head">
          <div>
            <strong>${escapeHtml(study.modality || 'Study')}${bodyPart}</strong>
            <p class="study-meta">Date: ${escapeHtml(study.study_date || 'Unknown')} - Pages: ${escapeHtml((study.source_pages || []).join(', ') || 'Unknown')}</p>
          </div>
        </div>
        <p><strong>Impression:</strong> ${escapeHtml(study.impression || 'None')}</p>
        <p><strong>Mechanism:</strong> ${escapeHtml(study.mechanism || 'None')}</p>
        <div class="findings">${findings || '<p class="study-meta">No structured findings extracted.</p>'}</div>
      </article>
    `;
  }).join('');
}

function renderChronologyDetails(encounters) {
  if (!encounters || encounters.length === 0) {
    elements.detailsList.className = 'studies-list empty-state';
    elements.detailsList.textContent = 'No chronology encounters were extracted.';
    return;
  }

  elements.detailsList.className = 'studies-list';
  elements.detailsList.innerHTML = encounters.map((encounter) => {
    return `
      <article class="study-card">
        <div class="study-head">
          <div>
            <strong>${escapeHtml(formatDisplayDate(encounter.encounter_date) || 'Unknown date')} - ${escapeHtml(encounter.provider || 'Unknown provider')}</strong>
            <p class="study-meta">${escapeHtml(encounter.specialty || 'Unknown specialty')} - ${escapeHtml(encounter.encounter_type || 'Unknown encounter type')} - Pages: ${escapeHtml((encounter.source_pages || []).join(', ') || 'Unknown')}</p>
          </div>
        </div>
        <p><strong>Timing:</strong> ${escapeHtml(encounter.accident_timing || 'DATE_UNCLEAR')} - <strong>Causation:</strong> ${escapeHtml(encounter.causation_assessment || 'UNCLEAR')}</p>
        <p><strong>Body parts:</strong> ${escapeHtml((encounter.body_parts || []).join(', ') || 'None')}</p>
        <p><strong>Symptoms:</strong> ${escapeHtml((encounter.symptoms || []).join(', ') || 'None')}</p>
        <p><strong>Diagnoses:</strong> ${escapeHtml((encounter.diagnoses || []).join(', ') || 'None')}</p>
        <p><strong>Treatments:</strong> ${escapeHtml((encounter.treatments || []).join(', ') || 'None')}</p>
        <p><strong>Medications:</strong> ${escapeHtml((encounter.medications || []).join(', ') || 'None')}</p>
        <p><strong>Work status:</strong> ${escapeHtml(encounter.work_status || 'None')}</p>
        <p><strong>Significance:</strong> ${escapeHtml(encounter.significance || 'None')}</p>
        <p><strong>Quote:</strong> ${escapeHtml(encounter.evidence_quote || 'None')}</p>
      </article>
    `;
  }).join('');
}

function renderSummary(payload) {
  const result = payload.result;
  const sourcePdfCount = (result.source_documents || []).length || 1;
  if (payload.workflow === 'imaging') {
    elements.summaryGrid.innerHTML = [
      summaryCard('Case ID', result.case_id),
      summaryCard('Model', result.model_name),
      summaryCard('Source PDFs', String(sourcePdfCount)),
      summaryCard('Candidate Pages', (result.candidate_pages || []).join(', ') || 'None'),
      summaryCard('Studies', String((result.studies || []).length)),
    ].join('');
  } else {
    const summary = result.summary || {};
    elements.summaryGrid.innerHTML = [
      summaryCard('Case ID', result.case_id),
      summaryCard('Model', result.model_name),
      summaryCard('Source PDFs', String(sourcePdfCount)),
      summaryCard('Encounters', String((result.encounters || []).length)),
      summaryCard('Providers', String(summary.provider_count || 0)),
      summaryCard('Post-Accident Entries', String(summary.post_accident_count || 0)),
      summaryCard('Comparisons', String(summary.comparison_count || 0)),
      summaryCard('Aggravation Candidates', String(summary.aggravation_candidate_count || 0)),
      summaryCard('First Post-Accident Date', formatDisplayDate(summary.first_post_accident_date || '')), 
      summaryCard('Body Parts', (summary.body_parts || []).join(', ') || 'None'),
      summaryCard('Gap Alerts', (summary.gap_alerts || []).join(' | ') || 'None'),
    ].join('');
  }
  elements.summaryGrid.classList.remove('hidden');
}

function renderComparisons(comparisons) {
  if (!comparisons || comparisons.length === 0) {
    elements.comparisonBlock.classList.remove('hidden');
    elements.comparisonList.className = 'comparison-list empty-state';
    elements.comparisonList.textContent = 'No pre/post comparison items were generated for this chronology run.';
    return;
  }

  elements.comparisonBlock.classList.remove('hidden');
  elements.comparisonList.className = 'comparison-list';
  elements.comparisonList.innerHTML = comparisons.map((comparison) => {
    const prePages = (comparison.pre_accident_pages || []).join(', ') || 'None';
    const postPages = (comparison.post_accident_pages || []).join(', ') || 'None';
    return `
      <article class="comparison-card">
        <div class="study-head">
          <div>
            <strong>${escapeHtml(comparison.body_part || 'Body part')}</strong>
            <div class="finding-classification comparison-label">${escapeHtml(comparison.comparison_label || 'UNCLEAR')}</div>
          </div>
        </div>
        <p><strong>Pre-Accident:</strong> ${escapeHtml(comparison.pre_accident_summary || 'None')}</p>
        <p><strong>Post-Accident:</strong> ${escapeHtml(comparison.post_accident_summary || 'None')}</p>
        <p><strong>Change:</strong> ${escapeHtml(comparison.change_summary || 'None')}</p>
        <p><strong>Attorney View:</strong> ${escapeHtml(comparison.aggravation_argument || 'None')}</p>
        <p><strong>Defense View:</strong> ${escapeHtml(comparison.defense_counterpoint || 'None')}</p>
        <p class="study-meta">Pre pages: ${escapeHtml(prePages)} | Post pages: ${escapeHtml(postPages)}</p>
      </article>
    `;
  }).join('');
}

function renderMeta(payload) {
  const result = payload.result || {};
  const sourceDocuments = result.source_documents || [];
  const extra = [
    payload.csv_report_path ? `<div><strong>CSV Report:</strong> ${escapeHtml(payload.csv_report_path)}</div>` : '',
    payload.docx_report_path ? `<div><strong>Word Report:</strong> ${escapeHtml(payload.docx_report_path)}</div>` : '',
  ].join('');
  const sourcePreview = sourceDocuments.length
    ? `<div><strong>Source PDFs:</strong> ${sourceDocuments.length}</div>
       <div class="source-list">${sourceDocuments.slice(0, 6).map((source) => {
         const label = source.intake_label || source.file_name;
         return `<div class="source-item">${escapeHtml(label)} (${escapeHtml(String(source.combined_page_start))}-${escapeHtml(String(source.combined_page_end))})</div>`;
       }).join('')}${sourceDocuments.length > 6 ? `<div class="source-item">+ ${escapeHtml(String(sourceDocuments.length - 6))} more</div>` : ''}</div>`
    : '';
  elements.runMeta.classList.remove('hidden');
  elements.runMeta.innerHTML = `
    <div><strong>Combined PDF:</strong> ${escapeHtml(payload.uploaded_pdf_path)}</div>
    ${sourcePreview}
    <div><strong>Markdown Report:</strong> ${escapeHtml(payload.markdown_report_path)}</div>
    <div><strong>JSON Report:</strong> ${escapeHtml(payload.json_report_path)}</div>
    ${extra}
  `;
}

function renderWorkflowState() {
  const workflow = state.activeWorkflow;
  const payload = state.results[workflow];

  elements.tabImaging.classList.toggle('active', workflow === 'imaging');
  elements.tabImaging.setAttribute('aria-selected', workflow === 'imaging' ? 'true' : 'false');
  elements.tabChronology.classList.toggle('active', workflow === 'chronology');
  elements.tabChronology.setAttribute('aria-selected', workflow === 'chronology' ? 'true' : 'false');

  if (workflow === 'imaging') {
    elements.runButton.textContent = 'Run Imaging Review';
    elements.resultsTitle.textContent = 'Imaging Review Results';
    elements.detailsTitle.textContent = 'Studies';
  } else {
    elements.runButton.textContent = 'Run Chronology Review';
    elements.resultsTitle.textContent = 'Chronology Review Results';
    elements.detailsTitle.textContent = 'Encounters';
  }

  if (!payload) {
    elements.summaryGrid.classList.add('hidden');
    elements.runMeta.classList.add('hidden');
    elements.comparisonBlock.classList.add('hidden');
    elements.notesList.className = 'notes-list empty-state';
    elements.notesList.textContent = workflow === 'imaging'
      ? 'Run an imaging review to see page signals and extraction notes here.'
      : 'Run a chronology review to see chunking and extraction notes here.';
    elements.detailsList.className = 'studies-list empty-state';
    elements.detailsList.textContent = workflow === 'imaging'
      ? 'Structured imaging findings will appear here.'
      : 'Structured chronology encounters will appear here.';
    elements.markdownReport.textContent = 'The saved report will appear here after a run.';
    renderQaPanel();
    return;
  }

  renderSummary(payload);
  renderMeta(payload);
  renderNotes(payload.result.notes || []);
  if (workflow === 'imaging') {
    elements.comparisonBlock.classList.add('hidden');
    renderImagingDetails(payload.result.studies || []);
  } else {
    renderComparisons(payload.result.comparisons || []);
    renderChronologyDetails(payload.result.encounters || []);
  }
  elements.markdownReport.textContent = payload.markdown_report || 'No markdown report text was returned.';
  renderQaPanel();
}

async function loadCapabilities() {
  if (bootCapabilities && Array.isArray(bootCapabilities.presets)) {
    return bootCapabilities;
  }

  const response = await fetch('/api/presets', { cache: 'no-store' });
  const payload = await response.json();
  if (!payload.ok) {
    throw new Error(payload.error || 'Failed to load presets.');
  }
  return payload;
}

async function loadPresets() {
  const payload = await loadCapabilities();
  state.presets = payload.presets || [];
  state.ocr = payload.ocr || state.ocr;
  elements.providerPreset.innerHTML = state.presets.map((preset) => {
    return `<option value="${escapeHtml(preset.name)}">${escapeHtml(preset.label)} (${escapeHtml(preset.model)})</option>`;
  }).join('');

  const remembered = window.localStorage.getItem('medreview_provider_preset');
  if (remembered && state.presets.some((item) => item.name === remembered)) {
    elements.providerPreset.value = remembered;
  }
  renderPresetCard();
}

async function loadSavedReviews() {
  const response = await fetch('/api/reports', { cache: 'no-store' });
  const payload = await response.json();
  if (!payload.ok) {
    throw new Error(payload.error || 'Could not load saved reviews.');
  }
  state.savedReviews = payload.reports || [];
  renderSavedReviewOptions();
}

async function loadSelectedSavedReview() {
  clearStatus();
  const reportPath = elements.savedReviewSelect.value;
  if (!reportPath) {
    setStatus('Please choose a saved review first.', true);
    return;
  }

  setBusy(true, 'Loading the saved review from the outputs folder...');
  try {
    const response = await fetch('/api/load-report', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      body: JSON.stringify({ report_path: reportPath }),
    });
    const payload = await response.json();
    if (!payload.ok) {
      throw new Error(payload.error || 'Could not load the saved review.');
    }
    applyLoadedReportPayload(payload);
    setStatus(`Loaded saved ${payload.workflow} review for ${payload.result.case_id}.`, false);
  } catch (error) {
    setStatus(error.message || 'Could not load the saved review.', true);
  } finally {
    setBusy(false);
  }
}

async function askAboutActiveReview() {
  clearStatus();
  const payload = getActivePayload();
  const reportPath = getActiveReportPath();
  const question = elements.qaQuestion.value.trim();
  if (!payload || !reportPath) {
    setStatus('Please run or open a saved review before asking a question.', true);
    return;
  }
  if (!question) {
    setStatus('Please enter a follow-up question first.', true);
    return;
  }

  setBusy(true, 'Asking the selected model about the loaded review...');
  try {
    const response = await fetch('/api/ask-review', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      body: JSON.stringify({
        report_path: reportPath,
        question,
        provider_preset: elements.providerPreset.value,
        model_override: elements.modelOverride.value.trim(),
      }),
    });
    const answerPayload = await response.json();
    if (!answerPayload.ok) {
      throw new Error(answerPayload.error || 'The review question failed.');
    }
    state.qaByReport[reportPath] = answerPayload.qa_history || [];
    if (answerPayload.report_payload) {
      applyLoadedReportPayload(answerPayload.report_payload);
    } else {
      renderQaPanel();
    }
    elements.qaQuestion.value = '';
    setStatus('Follow-up answer ready.', false);
  } catch (error) {
    setStatus(error.message || 'The review question failed.', true);
  } finally {
    setBusy(false);
    renderQaPanel();
  }
}

async function runHealthcheck() {
  clearStatus();
  setBusy(true, 'Checking the selected model...');
  try {
    const response = await fetch('/api/healthcheck', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      body: JSON.stringify({
        provider_preset: elements.providerPreset.value,
        model_override: elements.modelOverride.value.trim(),
      }),
    });
    const payload = await response.json();
    if (!payload.ok) {
      throw new Error(payload.error || 'Healthcheck failed.');
    }
    const health = payload.health;
    const status = health.ok ? 'reachable' : 'not ready';
    setStatus(`Provider ${health.kind}:${health.model} is ${status}. ${health.message || ''}`.trim(), !health.ok);
  } catch (error) {
    setStatus(error.message || 'Healthcheck failed.', true);
  } finally {
    setBusy(false);
  }
}

async function fetchJob(jobId) {
  const response = await fetch(`/api/jobs/${jobId}`, { cache: 'no-store' });
  const payload = await response.json();
  if (!payload.ok) {
    throw new Error(payload.error || 'Job lookup failed.');
  }
  return payload.job;
}

function stopJobPolling() {
  if (state.jobPollHandle) {
    window.clearInterval(state.jobPollHandle);
    state.jobPollHandle = null;
  }
}

async function pollActiveJob() {
  if (!state.activeJobId) {
    return;
  }

  try {
    const job = await fetchJob(state.activeJobId);
    showJobPanel(job);

    if (job.status === 'completed' && job.result_payload) {
      stopJobPolling();
      state.activeJobId = null;
      hideJobPanel();
      applyLoadedReportPayload(job.result_payload);
      await loadSavedReviews();
      setBusy(false);
      setStatus(`Completed ${job.case_id}.`, false);
      return;
    }

    if (job.status === 'failed') {
      stopJobPolling();
      state.activeJobId = null;
      hideJobPanel();
      setBusy(false);
      setStatus(job.error || job.message || 'The review failed.', true);
    }
  } catch (error) {
    stopJobPolling();
    state.activeJobId = null;
    hideJobPanel();
    setBusy(false);
    setStatus(error.message || 'Could not read job status.', true);
  }
}

function startJobPolling(job) {
  stopJobPolling();
  state.activeJobId = job.job_id;
  showJobPanel(job);
  state.jobPollHandle = window.setInterval(() => {
    pollActiveJob().catch((error) => setStatus(error.message || 'Could not poll the review job.', true));
  }, 1000);
  pollActiveJob().catch((error) => setStatus(error.message || 'Could not poll the review job.', true));
}

async function runActiveWorkflow() {
  clearStatus();
  if (!state.selectedFiles.length) {
    setStatus('Please choose one or more PDFs before running the review.', true);
    return;
  }
  if (!elements.accidentDate.value) {
    setStatus('Please enter the date of the accident.', true);
    return;
  }

  const workflow = state.activeWorkflow;
  const endpoint = workflow === 'chronology' ? '/api/run-chronology' : '/api/run-imaging';
  const label = workflow === 'chronology' ? 'chronology' : 'imaging';

  const filesToUpload = state.fileStore ? Array.from(state.fileStore.files || []) : state.selectedFiles;
  const formData = new FormData();
  filesToUpload.forEach((file) => {
    formData.append('pdf_file', file, getDisplayFileName(file));
  });
  formData.append('selected_file_count', String(filesToUpload.length));
  formData.append('accident_date', elements.accidentDate.value);
  formData.append('provider_preset', elements.providerPreset.value);
  formData.append('case_label', elements.caseLabel.value.trim());
  formData.append('client_name', elements.clientName.value.trim());
  formData.append('model_override', elements.modelOverride.value.trim());
  formData.append('ocr_mode', elements.ocrMode.value);
  formData.append('jurisdiction', 'WI');

  setBusy(true, `Starting the ${label} review across ${state.selectedFiles.length} PDF(s). This may take a while on larger bundles or bigger models...`);
  try {
    const response = await fetch(endpoint, {
      method: 'POST',
      cache: 'no-store',
      body: formData,
    });
    const payload = await response.json();
    if (!payload.ok) {
      throw new Error(payload.error || `The ${label} review did not start.`);
    }
    startJobPolling(payload.job);
    setStatus(`Started ${label} review for ${payload.job.case_id} using ${state.selectedFiles.length} PDF(s).`, false);
  } catch (error) {
    hideJobPanel();
    setBusy(false);
    setStatus(error.message || `The ${label} review did not start.`, true);
  }
}

function switchWorkflow(workflow) {
  state.activeWorkflow = workflow;
  renderWorkflowState();
}

function addGlobalDropGuards() {
  document.addEventListener('dragover', (event) => {
    event.preventDefault();
  });
  document.addEventListener('drop', (event) => {
    if (!elements.dropZone.contains(event.target)) {
      event.preventDefault();
    }
  });
}

function wireDropZone() {
  const openFilePicker = () => {
    elements.fileInput.value = '';
    elements.fileInput.click();
  };
  const openFolderPicker = () => {
    elements.folderInput.value = '';
    elements.folderInput.click();
  };

  elements.dropZone.addEventListener('click', (event) => {
    if (event.target.closest('.drop-tool-button')) {
      return;
    }
    event.preventDefault();
    openFilePicker();
  });
  elements.dropZone.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openFilePicker();
    }
  });

  elements.chooseFilesButton.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    openFilePicker();
  });

  elements.chooseFolderButton.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    openFolderPicker();
  });

  elements.clearFilesButton.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    clearSelectedFiles();
    setStatus('Selection cleared. Add files or a folder to start a new case bundle.', false);
  });

  elements.fileInput.addEventListener('change', (event) => {
    setSelectedFiles(event.target.files || [], { append: true });
  });

  elements.folderInput.addEventListener('change', (event) => {
    setSelectedFiles(event.target.files || [], { append: true });
  });

  ['dragenter', 'dragover'].forEach((eventName) => {
    elements.dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();
      elements.dropZone.classList.add('drag-over');
    });
  });

  ['dragleave', 'drop'].forEach((eventName) => {
    elements.dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (eventName === 'drop') {
        const fileList = event.dataTransfer && event.dataTransfer.files ? event.dataTransfer.files : [];
        setSelectedFiles(fileList, { append: true });
      }
      elements.dropZone.classList.remove('drag-over');
    });
  });
}

async function boot() {
  ensureElements();
  state.fileStore = typeof DataTransfer === 'function' ? new DataTransfer() : null;
  addGlobalDropGuards();
  wireDropZone();
  elements.providerPreset.addEventListener('change', () => {
    window.localStorage.setItem('medreview_provider_preset', elements.providerPreset.value);
    renderPresetCard();
  });
  elements.tabImaging.addEventListener('click', () => switchWorkflow('imaging'));
  elements.tabChronology.addEventListener('click', () => switchWorkflow('chronology'));
  elements.healthcheckButton.addEventListener('click', runHealthcheck);
  elements.runButton.addEventListener('click', runActiveWorkflow);
  elements.refreshReviewsButton.addEventListener('click', () => {
    loadSavedReviews()
      .then(() => setStatus('Saved review list refreshed.', false))
      .catch((error) => setStatus(error.message || 'Could not refresh saved reviews.', true));
  });
  elements.loadReviewButton.addEventListener('click', loadSelectedSavedReview);
  elements.askReviewButton.addEventListener('click', askAboutActiveReview);

  try {
    await loadPresets();
    await loadSavedReviews();
    renderWorkflowState();
    hideJobPanel();
    const ocrStatus = state.ocr.available ? 'OCR fallback is ready.' : 'OCR fallback is not installed on this machine yet.';
    setStatus(`GUI ready. Choose a workflow, drop in a PDF, enter the accident date, and begin. ${ocrStatus}`, false);
  } catch (error) {
    setStatus(error.message || 'The GUI could not load its presets.', true);
  }
}

window.addEventListener('error', (event) => {
  setStatus(`GUI error: ${event.message}`, true);
});
window.addEventListener('unhandledrejection', (event) => {
  const reason = event.reason && event.reason.message ? event.reason.message : String(event.reason || 'Unknown error');
  setStatus(`GUI error: ${reason}`, true);
});

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    boot().catch((error) => setStatus(error.message || 'The GUI could not start.', true));
  });
} else {
  boot().catch((error) => setStatus(error.message || 'The GUI could not start.', true));
}


















