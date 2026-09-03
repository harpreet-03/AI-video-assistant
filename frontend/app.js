// app.js

let currentMeetingId = null;
let pollInterval = null;

// --- DOM Elements ---
const stateUpload = document.getElementById('state-upload');
const stateProcessing = document.getElementById('state-processing');
const stateResults = document.getElementById('state-results');

const meetingListEl = document.getElementById('meeting-list');
const btnNewMeeting = document.getElementById('btn-new-meeting');

// Upload
const dropzone = document.getElementById('file-dropzone');
const fileInput = document.getElementById('file-input');
const fileError = document.getElementById('file-error');
const recordButton = document.getElementById('btn-record');
const recordStatus = document.getElementById('record-status');

// Processing
const processingStatus = document.getElementById('processing-status');
const processingError = document.getElementById('processing-error');

// Results
const resTitle = document.getElementById('res-title');
const resMeta = document.getElementById('res-meta');
const tabs = document.querySelectorAll('.tab-btn');
const tabContents = document.querySelectorAll('.tab-content');

// Chat
const chatMessages = document.getElementById('chat-messages');
const chatInput = document.getElementById('chat-input');
const btnChatSend = document.getElementById('btn-chat-send');
const transcriptModes = document.querySelectorAll('.transcript-mode');

let recorder = null;
let recorderStream = null;
let recordedChunks = [];

function selectedLanguage() {
  return document.querySelector('input[name="language"]:checked')?.value || 'english';
}


// --- Initialization ---
document.addEventListener('DOMContentLoaded', () => {
  loadSidebar();

  // File processing
  dropzone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    fileError.style.display = 'none';
    const formData = new FormData();
    formData.append('file', file);
    formData.append('language', selectedLanguage());

    // Switch UI to show uploading (optional, but good UX)
    switchState('processing');
    processingStatus.textContent = "Uploading file...";

    try {
      const res = await fetch('/api/meetings', { method: 'POST', body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Upload failed');

      startPolling(data.id);
    } catch (err) {
      fileError.textContent = err.message;
      fileError.style.display = 'block';
      switchState('upload');
    }

    // Reset file input
    fileInput.value = '';
  });

  recordButton?.addEventListener('click', async () => {
    if (recorder?.state === 'recording') {
      recorder.stop();
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      recordStatus.textContent = 'Recording is not supported in this browser.';
      return;
    }

    try {
      recorderStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recordedChunks = [];
      recorder = new MediaRecorder(recorderStream, { mimeType: 'audio/webm' });
      recorder.addEventListener('dataavailable', (event) => {
        if (event.data.size) recordedChunks.push(event.data);
      });
      recorder.addEventListener('stop', () => {
        recorderStream?.getTracks().forEach((track) => track.stop());
        const recording = new File([new Blob(recordedChunks, { type: 'audio/webm' })], 'browser-recording.webm', {
          type: 'audio/webm'
        });
        const formData = new FormData();
        formData.append('file', recording);
        formData.append('language', selectedLanguage());
        recordButton.disabled = true;
        recordStatus.textContent = 'Uploading recording...';
        switchState('processing');
        processingStatus.textContent = 'Uploading recording...';
        fetch('/api/meetings', { method: 'POST', body: formData })
          .then(async (res) => {
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || 'Recording upload failed');
            startPolling(data.id);
          })
          .catch((error) => {
            recordStatus.textContent = error.message;
            switchState('upload');
          })
          .finally(() => {
            recordButton.disabled = false;
            recordStatus.textContent = 'Microphone access stays in your browser.';
          });
      });
      recorder.start();
      recordButton.textContent = 'Stop and analyze recording';
      recordStatus.textContent = 'Recording in progress...';
    } catch (error) {
      recordStatus.textContent = `Microphone unavailable: ${error.message}`;
    }
  });

  // Tab switching & lazy feature loading
  tabs.forEach(btn => {
    btn.addEventListener('click', () => {
      // update UI
      tabs.forEach(t => t.classList.remove('active'));
      tabContents.forEach(c => c.classList.remove('active'));
      btn.classList.add('active');

      const tabName = btn.getAttribute('data-tab');
      const contentEl = document.getElementById(`tab-${tabName}`);
      contentEl.classList.add('active');

      // if not loaded, fetch it
      if (tabName !== 'transcript' && contentEl.innerHTML.includes('loading-text')) {
        loadFeature(tabName);
      }
    });
  });

  transcriptModes.forEach((button) => {
    button.addEventListener('click', () => {
      transcriptModes.forEach((item) => item.classList.toggle('active', item === button));
      const sourceMode = button.dataset.transcriptMode === 'source';
      document.getElementById('transcript-english').hidden = sourceMode;
      document.getElementById('transcript-source').hidden = !sourceMode;
    });
  });

  // Chat
  btnChatSend.addEventListener('click', sendChatMessage);
  chatInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') sendChatMessage();
  });

  // New Meeting
  btnNewMeeting.addEventListener('click', () => {
    stopPolling();
    currentMeetingId = null;
    switchState('upload');
    loadSidebar(); // refresh list
  });
});


// --- Core Functions ---

function switchState(state) {
  stateUpload.classList.remove('active');
  stateProcessing.classList.remove('active');
  stateResults.classList.remove('active');

  if (state === 'upload') stateUpload.classList.add('active');
  if (state === 'processing') stateProcessing.classList.add('active');
  if (state === 'results') stateResults.classList.add('active');
}

async function loadSidebar() {
  try {
    const res = await fetch('/api/meetings');
    const meetings = await res.json();

    meetingListEl.innerHTML = '';
    meetings.forEach(m => {
      const el = document.createElement('div');
      el.className = `meeting-item ${m.id === currentMeetingId ? 'active' : ''}`;

      const titleStr = m.title || 'Untitled recording';
      const dateStr = new Date(m.created_at).toLocaleDateString();

      el.innerHTML = `
        <div class="meeting-title">${escapeHtml(titleStr)}</div>
        <div class="meeting-meta">
          <span>${dateStr}</span>
          <span class="status-badge ${m.status}">${m.status}</span>
        </div>
        <div class="meeting-actions">
          <button class="history-action rename-meeting" type="button" title="Rename recording">Rename</button>
          <button class="history-action delete-meeting" type="button" title="Delete recording">Delete</button>
        </div>
      `;

      el.addEventListener('click', () => {
        if (m.status === 'ready') {
          loadMeetingResults(m.id);
        } else {
          startPolling(m.id);
        }
      });

      el.querySelector('.rename-meeting').addEventListener('click', (event) => {
        event.stopPropagation();
        renameMeeting(m.id, titleStr);
      });
      el.querySelector('.delete-meeting').addEventListener('click', (event) => {
        event.stopPropagation();
        deleteMeeting(m.id, titleStr);
      });

      meetingListEl.appendChild(el);
    });
  } catch (err) {
    console.error("Failed to load sidebar", err);
  }
}

function escapeHtml(value) {
  const div = document.createElement('div');
  div.textContent = value;
  return div.innerHTML;
}

async function renameMeeting(meetingId, currentTitle) {
  const title = window.prompt('Name this recording', currentTitle);
  if (title === null || !title.trim()) return;
  const res = await fetch(`/api/meetings/${meetingId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: title.trim() })
  });
  const data = await res.json();
  if (!res.ok) return window.alert(data.detail || 'Could not rename recording.');
  if (meetingId === currentMeetingId) resTitle.textContent = data.title;
  loadSidebar();
}

async function deleteMeeting(meetingId, title) {
  if (!window.confirm(`Delete "${title}" and its transcript?`)) return;
  const res = await fetch(`/api/meetings/${meetingId}`, { method: 'DELETE' });
  if (!res.ok) {
    const data = await res.json();
    return window.alert(data.detail || 'Could not delete recording.');
  }
  if (meetingId === currentMeetingId) {
    currentMeetingId = null;
    stopPolling();
    switchState('upload');
  }
  loadSidebar();
}

function startPolling(meetingId) {
  currentMeetingId = meetingId;
  switchState('processing');
  processingError.style.display = 'none';
  processingStatus.textContent = 'Pipeline active...';

  if (pollInterval) clearInterval(pollInterval);

  pollInterval = setInterval(async () => {
    try {
      const res = await fetch(`/api/meetings/${meetingId}`);
      if (!res.ok) throw new Error('Failed to fetch status');
      const m = await res.json();

      processingStatus.textContent = `Status: ${m.status}`;

      if (m.status === 'ready') {
        clearInterval(pollInterval);
        loadMeetingResults(meetingId, m);
      } else if (m.status === 'failed') {
        clearInterval(pollInterval);
        processingError.textContent = `Error: ${m.error}`;
        processingError.style.display = 'block';
      }
    } catch (err) {
      console.error(err);
    }
  }, 2000);
}

function stopPolling() {
  if (pollInterval) {
    clearInterval(pollInterval);
    pollInterval = null;
  }
}

async function loadMeetingResults(meetingId, preloadedData = null) {
  stopPolling();
  currentMeetingId = meetingId;
  switchState('results');
  loadSidebar(); // update active state in sidebar

  try {
    const m = preloadedData || await (await fetch(`/api/meetings/${meetingId}`)).json();

    resTitle.textContent = m.title || "Meeting Insights";
    resMeta.textContent = `Source: ${m.source} • Lang: ${m.language}`;

    // Reset tabs
    document.getElementById('transcript-english').textContent = m.english_transcript || m.transcript || "No transcript available.";
    const sourceTranscript = document.getElementById('transcript-source');
    sourceTranscript.textContent = m.source_transcript || m.transcript || "No source transcript available.";
    const sourceModeButton = document.querySelector('[data-transcript-mode="source"]');
    sourceModeButton.disabled = !m.source_transcript;

    ['summary', 'action_items', 'key_decisions', 'open_questions'].forEach(feat => {
      const el = document.getElementById(`tab-${feat}`);
      if (m[feat]) {
        // use marked.js in reality, but here we just do basic line breaks for demo, 
        // or just rely on pre-wrap if it's text. Let's use pre-wrap style.
        el.style.whiteSpace = 'pre-wrap';
        el.textContent = m[feat];
      } else {
        el.innerHTML = `<div class="loading-text">Not generated yet. Click to generate.</div>`;
      }
    });

    // Clear chat
    chatMessages.innerHTML = `<div class="msg ai">I'm ready to answer questions based on this video's context.</div>`;

    // Auto-load summary if it's active tab and empty
    const activeTab = document.querySelector('.tab-btn.active').getAttribute('data-tab');
    if (activeTab !== 'transcript' && !m[activeTab]) {
      loadFeature(activeTab);
    }

  } catch (err) {
    console.error("Failed to load results", err);
  }
}

async function loadFeature(featureType) {
  const el = document.getElementById(`tab-${featureType}`);
  el.innerHTML = `<div class="loading-text">Generating via LLM...</div>`;
  el.style.whiteSpace = 'normal';

  try {
    const res = await fetch(`/api/meetings/${currentMeetingId}/features`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ types: [featureType] })
    });
    const data = await res.json();

    if (data[featureType]) {
      el.style.whiteSpace = 'pre-wrap';
      el.textContent = data[featureType];

      // Also grab title in background if it wasn't there
      fetch(`/api/meetings/${currentMeetingId}/features`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ types: ['title'] })
      }).then(r => r.json()).then(d => {
        if (d.title) resTitle.textContent = d.title;
        loadSidebar();
      });

    } else {
      el.innerHTML = `<div class="error-text">Failed to generate.</div>`;
    }
  } catch (err) {
    el.innerHTML = `<div class="error-text">${err.message}</div>`;
  }
}

async function sendChatMessage() {
  const q = chatInput.value.trim();
  if (!q || !currentMeetingId) return;

  // Add user msg
  const userMsg = document.createElement('div');
  userMsg.className = 'msg user';
  userMsg.textContent = q;
  chatMessages.appendChild(userMsg);

  chatInput.value = '';
  chatInput.disabled = true;
  btnChatSend.disabled = true;
  chatMessages.scrollTop = chatMessages.scrollHeight;

  // Add loading AI msg
  const aiMsg = document.createElement('div');
  aiMsg.className = 'msg ai';
  aiMsg.innerHTML = '<span class="loading-text">Thinking...</span>';
  chatMessages.appendChild(aiMsg);
  chatMessages.scrollTop = chatMessages.scrollHeight;

  try {
    const res = await fetch(`/api/meetings/${currentMeetingId}/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: q })
    });
    const data = await res.json();

    if (!res.ok) throw new Error(data.detail || 'Failed to answer');

    aiMsg.style.whiteSpace = 'pre-wrap';
    aiMsg.textContent = data.answer;
  } catch (err) {
    aiMsg.innerHTML = `<span class="error-text">Error: ${err.message}</span>`;
  } finally {
    chatInput.disabled = false;
    btnChatSend.disabled = false;
    chatInput.focus();
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
}
